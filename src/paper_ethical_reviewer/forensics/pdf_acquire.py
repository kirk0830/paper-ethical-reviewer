"""取证数值获取 PDF 通道：文本层 Markdown 表格 + 矢量图形层坐标。

文本层通道解析 MinerU/PaddleOCR 等产出的 Markdown 管道表，复用
``acquire`` 的数值列检测框架；``agree_sequences`` 对本地与 OCR 两条
通道的候选序列做逐点比对，仅一致数值计证据，不一致处标记疑转录误差
并封顶降级。

矢量层通道使用 pypdfium2 已暴露的页面对象与原生路径操作符 API
（``PdfPage.get_objects()`` + ``pypdfium2.raw`` 的 ``FPDFPath_*``），
按绘制顺序提取闭合填充路径（散点/柱标记）的包围盒中心与宽高，坐标
量化到 ``_VECTOR_DECIMALS`` 位小数后复用数值列检测框架。
"""

from __future__ import annotations

import math
import re
from ctypes import c_int
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_raw

from paper_ethical_reviewer.forensics.acquire import (
    AcquiredSequence,
    Table,
    analyze_table,
)
from paper_ethical_reviewer.forensics.schema import (
    CandidateSequence,
    ReplayGrade,
)

AgreementStatus = Literal[
    "agree",
    "partial",
    "mismatch",
    "local_only",
    "ocr_only",
]

_PAGE_ANCHOR_RE = re.compile(r"<!--\s*page:\s*(\d+)\s*-->")
_SEPARATOR_CELL_RE = re.compile(r"^:?-+:?$")
_PIPE_SPLIT_RE = re.compile(r"(?<!\\)\|")
_VECTOR_DECIMALS = 4
_VECTOR_COLUMNS = ("x", "y", "width", "height")


class PdfAcquisitionError(ValueError):
    """PDF 文件缺失、无法打开、损坏或页码越界。"""


def _split_table_row(line: str) -> list[str] | None:
    """把一行 Markdown 管道表拆成单元格列表。

    Args:
        line: 原始文本行。

    Returns:
        单元格列表（已去除首尾空白与转义反斜杠）；该行不含管道符时
        返回 None。
    """
    stripped = line.strip()
    if "|" not in stripped:
        return None
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [
        cell.strip().replace("\\|", "|")
        for cell in _PIPE_SPLIT_RE.split(stripped)
    ]


def _is_separator_row(cells: list[str]) -> bool:
    """判断单元格行是否为 Markdown 表格分隔行。

    Args:
        cells: 单元格列表。

    Returns:
        所有单元格均匹配 ``:?-+:?`` 时返回 True。
    """
    if not cells:
        return False
    return all(_SEPARATOR_CELL_RE.match(cell) for cell in cells)


def extract_tables_from_markdown(
    markdown: str,
    *,
    source: str,
) -> list[AcquiredSequence]:
    """从 Markdown 文本解析管道表格并提取数值列。

    表格以表头行 + 分隔行（如 ``| --- | --- |``）识别，数据行延续到
    不再含管道符、遇到空行或页码锚点 ``<!-- page: N -->`` 为止。行号
    锚点记录原始 Markdown 行号（1 起），表序号按出现顺序从 1 起编号；
    表格前最近的页码锚点写入 ``page=`` 锚点片段。

    Args:
        markdown: 含管道表格的 Markdown 文本（可为 MinerU/PaddleOCR
            抽取结果或本地抽取结果）。
        source: 文档/页来源标识，写入 ``file=`` 锚点与 ``document``。

    Returns:
        每条合格数值列对应的 ``AcquiredSequence`` 列表；无表格或无数值
        列时返回空列表。畸形表格不会抛异常，按解析结果尽力提取。
    """
    lines = markdown.splitlines()
    results: list[AcquiredSequence] = []
    table_index = 0
    current_page: int | None = None
    index = 0
    total = len(lines)
    while index < total:
        line = lines[index]
        anchor = _PAGE_ANCHOR_RE.search(line)
        if anchor:
            current_page = int(anchor.group(1))
            index += 1
            continue
        header_cells = _split_table_row(line)
        if header_cells is None or index + 1 >= total:
            index += 1
            continue
        separator_cells = _split_table_row(lines[index + 1])
        if separator_cells is None or not _is_separator_row(separator_cells):
            index += 1
            continue
        rows: list[tuple[int, list[object]]] = [(index + 1, header_cells)]
        cursor = index + 2
        while cursor < total:
            if _PAGE_ANCHOR_RE.search(lines[cursor]):
                break
            cells = _split_table_row(lines[cursor])
            if cells is None or _is_separator_row(cells):
                break
            rows.append((cursor + 1, list(cells)))
            cursor += 1
        table_index += 1
        anchor_parts = [f"table={table_index}"]
        if current_page is not None:
            anchor_parts.append(f"page={current_page}")
        results.extend(
            analyze_table(
                Table(sheet="", rows=rows),
                document=source,
                source_label=source,
                anchor_parts=tuple(anchor_parts),
            )
        )
        index = cursor
    return results


@dataclass(frozen=True)
class SequenceAgreement:
    """一条本地/OCR 候选序列的逐点一致性比对结果。

    Attributes:
        local: 本地通道候选序列（仅 OCR 通道存在时为 None）。
        ocr: OCR 通道候选序列（仅本地通道存在时为 None）。
        status: 比对状态：``agree``（全部一致）、``partial``（部分
            一致或长度不同）、``mismatch``（逐点均不一致）、
            ``local_only`` / ``ocr_only``（仅单通道有该列）。
        agreed_values: 一致数值（按顺序，仅这些值可计证据）。
        mismatched_indices: 不一致或缺失的 0 起点索引。
        max_abs_diff: 重叠区间逐点绝对差的最大值；无重叠时为 None。
        grade_cap: 证据分级上限：``agree`` 为 A，``partial`` 封顶 B，
            其余为 C。
    """

    local: AcquiredSequence | None
    ocr: AcquiredSequence | None
    status: AgreementStatus
    agreed_values: tuple[float, ...]
    mismatched_indices: tuple[int, ...]
    max_abs_diff: float | None
    grade_cap: ReplayGrade


@dataclass(frozen=True)
class AgreementResult:
    """双通道一致性比对的汇总结果。

    Attributes:
        tol: 比对采用的绝对容差。
        items: 每条列对齐结果的元组（按本地序列顺序，尾部追加仅 OCR
            序列）。
    """

    tol: float
    items: tuple[SequenceAgreement, ...]

    def evidence_items(self) -> list[SequenceAgreement]:
        """返回可计证据的条目。

        Returns:
            状态为 ``agree`` 或 ``partial`` 且含一致数值的条目列表。
        """
        return [
            item
            for item in self.items
            if item.status in ("agree", "partial") and item.agreed_values
        ]

    def evidence_candidates(self) -> list[CandidateSequence]:
        """构造仅含一致数值的候选序列列表。

        Returns:
            每条可计证据条目对应一个 ``CandidateSequence``，其
            ``location`` 末尾追加 ``agreement=<status>`` 标记。
        """
        candidates: list[CandidateSequence] = []
        for item in self.evidence_items():
            base = item.local if item.local is not None else item.ocr
            if base is None:
                continue
            location = base.sequence.location
            suffix = f"agreement={item.status}"
            if location:
                location = f"{location};{suffix}"
            else:
                location = suffix
            candidates.append(
                CandidateSequence(
                    values=list(item.agreed_values),
                    document=base.sequence.document,
                    location=location,
                )
            )
        return candidates


def _location_fields(location: str) -> dict[str, str]:
    """把 ``key=value;...`` 形式的 location 拆成字段字典。

    Args:
        location: ``location`` 锚点字符串。

    Returns:
        字段名到首次出现值的映射。
    """
    fields: dict[str, str] = {}
    for part in location.split(";"):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        fields.setdefault(key.strip(), value.strip())
    return fields


def _normalized_column_name(item: AcquiredSequence) -> str:
    """返回规范化后的列名（空白折叠、大小写归一）。

    Args:
        item: 候选序列条目。

    Returns:
        规范化列名；无列名时为空串。
    """
    return " ".join(item.column_name.split()).casefold()


def _position_key(item: AcquiredSequence) -> tuple[str, str, str]:
    """返回按表/页/列位置对齐的键。

    Args:
        item: 候选序列条目。

    Returns:
        三元组 ``(表或工作表标识, 页码, 列号)``。
    """
    fields = _location_fields(item.sequence.location)
    table_id = fields.get("table") or fields.get("sheet") or ""
    page = fields.get("page") or ""
    column = item.column_ref or fields.get("column") or ""
    return (table_id, page, column)


def _find_pair(
    local: AcquiredSequence,
    ocr_items: list[AcquiredSequence],
    used: list[bool],
) -> int | None:
    """为一条本地序列寻找对应的未使用 OCR 序列。

    依次尝试：位置键 + 列名均一致、位置键一致、列名一致（忽略表序）。

    Args:
        local: 本地序列。
        ocr_items: OCR 序列列表。
        used: 标记 OCR 序列是否已被占用的布尔列表（原地读）。

    Returns:
        匹配到的 OCR 序列索引；无匹配时返回 None。
    """
    local_name = _normalized_column_name(local)
    local_pos = _position_key(local)
    available = [i for i in range(len(ocr_items)) if not used[i]]
    if local_name:
        for candidate in available:
            item = ocr_items[candidate]
            if (
                _position_key(item) == local_pos
                and _normalized_column_name(item) == local_name
            ):
                return candidate
    else:
        for candidate in available:
            if _position_key(ocr_items[candidate]) == local_pos:
                return candidate
    for candidate in available:
        if _position_key(ocr_items[candidate]) == local_pos:
            return candidate
    if local_name:
        for candidate in available:
            if _normalized_column_name(ocr_items[candidate]) == local_name:
                return candidate
    return None


def _compare_pair(
    local: AcquiredSequence,
    ocr: AcquiredSequence,
    tol: float,
) -> SequenceAgreement:
    """逐点比较一对已对齐的本地/OCR 序列。

    Args:
        local: 本地序列。
        ocr: OCR 序列。
        tol: 绝对容差（非负有限）。

    Returns:
        对应的 ``SequenceAgreement``。
    """
    local_values = local.sequence.values
    ocr_values = ocr.sequence.values
    overlap = min(len(local_values), len(ocr_values))
    agreed: list[float] = []
    mismatched: list[int] = []
    max_diff = 0.0
    for index in range(overlap):
        diff = abs(local_values[index] - ocr_values[index])
        max_diff = max(max_diff, diff)
        if diff <= tol:
            agreed.append(local_values[index])
        else:
            mismatched.append(index)
    for index in range(overlap, max(len(local_values), len(ocr_values))):
        mismatched.append(index)
    if not mismatched:
        status: AgreementStatus = "agree"
        cap: ReplayGrade = "A"
    elif agreed:
        status = "partial"
        cap = "B"
    else:
        status = "mismatch"
        cap = "C"
    return SequenceAgreement(
        local=local,
        ocr=ocr,
        status=status,
        agreed_values=tuple(agreed),
        mismatched_indices=tuple(mismatched),
        max_abs_diff=max_diff,
        grade_cap=cap,
    )


def agree_sequences(
    local: list[AcquiredSequence],
    ocr: list[AcquiredSequence],
    *,
    tol: float,
) -> AgreementResult:
    """对本地与 OCR 双通道候选序列做对齐与逐点一致性比对。

    列对齐按 ``location`` 中的表序/页码/列号与列名依次尝试匹配；仅
    逐点绝对差不超过 ``tol`` 的数值进入 ``agreed_values``，不一致值
    记入 ``mismatched_indices`` 并封顶分级（部分一致封顶 B，全不一致
    或单通道封顶 C）。

    Args:
        local: 本地通道候选序列列表。
        ocr: OCR 通道候选序列列表。
        tol: 逐点一致的绝对容差（≥0 的有限数值）。

    Returns:
        含每条对齐结果与证据候选构造方法的 ``AgreementResult``。

    Raises:
        ValueError: ``tol`` 为负或非有限数值。
    """
    if not math.isfinite(tol) or tol < 0:
        raise ValueError("tol 必须为非负有限数值")
    used = [False] * len(ocr)
    items: list[SequenceAgreement] = []
    for local_item in local:
        match_index = _find_pair(local_item, ocr, used)
        if match_index is None:
            items.append(
                SequenceAgreement(
                    local=local_item,
                    ocr=None,
                    status="local_only",
                    agreed_values=(),
                    mismatched_indices=(),
                    max_abs_diff=None,
                    grade_cap="C",
                )
            )
            continue
        used[match_index] = True
        items.append(_compare_pair(local_item, ocr[match_index], tol))
    for index, ocr_item in enumerate(ocr):
        if used[index]:
            continue
        items.append(
            SequenceAgreement(
                local=None,
                ocr=ocr_item,
                status="ocr_only",
                agreed_values=(),
                mismatched_indices=(),
                max_abs_diff=None,
                grade_cap="C",
            )
        )
    return AgreementResult(tol=tol, items=tuple(items))


def _is_closed_filled_path(obj: pdfium.PdfObject) -> bool:
    """判断页面路径对象是否为闭合填充图形（散点/柱标记候选）。

    Args:
        obj: pypdfium2 页面对象（类型应为 ``FPDF_PAGEOBJ_PATH``）。

    Returns:
        填充模式非 NONE 且最后一段带闭合标记时返回 True。
    """
    raw = obj.raw
    fill_mode = c_int()
    stroke = c_int()
    if not pdfium_raw.FPDFPath_GetDrawMode(raw, fill_mode, stroke):
        return False
    if fill_mode.value == pdfium_raw.FPDF_FILLMODE_NONE:
        return False
    segment_count = pdfium_raw.FPDFPath_CountSegments(raw)
    if segment_count <= 0:
        return False
    last_segment = pdfium_raw.FPDFPath_GetPathSegment(raw, segment_count - 1)
    return bool(pdfium_raw.FPDFPathSegment_GetClose(last_segment))


def _quantize(value: float) -> float:
    """把矢量坐标量化到固定小数位并消除负零。

    Args:
        value: 原始坐标值。

    Returns:
        量化后的坐标值。
    """
    rounded = round(float(value), _VECTOR_DECIMALS)
    return 0.0 if rounded == 0 else rounded


def extract_vector_coordinates(
    pdf_path: Path,
    *,
    page_index: int = 0,
) -> list[AcquiredSequence]:
    """从 PDF 矢量图形层按绘制顺序提取散点/柱标记坐标。

    遍历指定页的页面对象，筛选闭合填充路径（忽略描边轴线、开放折线
    与文本对象），取包围盒中心 ``(x, y)`` 与宽高作为四列表格的一行，
    复用数值列检测框架产出 ``x``/``y``（以及变化的 ``width``/
    ``height``）候选序列。坐标来自 pdfium 单精度路径点，量化到
    ``_VECTOR_DECIMALS`` 位小数。

    Args:
        pdf_path: PDF 文件路径。
        page_index: 0 起页码。

    Returns:
        每条合格坐标列对应的 ``AcquiredSequence`` 列表；无闭合填充
        路径或列不满足数值列条件时返回空列表。

    Raises:
        PdfAcquisitionError: 文件不存在、无法打开、损坏或页码越界。
    """
    target = Path(pdf_path)
    if not target.is_file():
        raise PdfAcquisitionError(f"PDF 文件不存在: {target.name}")
    try:
        document = pdfium.PdfDocument(str(target))
    except Exception as exc:
        raise PdfAcquisitionError(
            f"无法打开 PDF 文件 {target.name}: {exc}"
        ) from exc
    try:
        page_count = len(document)
        if page_index < 0 or page_index >= page_count:
            raise PdfAcquisitionError(
                f"页码越界: {page_index}（共 {page_count} 页）"
            )
        page = document.get_page(page_index)
        try:
            rows: list[tuple[int, list[object]]] = [(1, list(_VECTOR_COLUMNS))]
            object_order = 0
            for obj in page.get_objects():
                if obj.type != pdfium_raw.FPDF_PAGEOBJ_PATH:
                    continue
                if not _is_closed_filled_path(obj):
                    continue
                left, bottom, right, top = obj.get_bounds()
                width = right - left
                height = top - bottom
                if width <= 0 or height <= 0:
                    continue
                coords = (left, bottom, right, top)
                if not all(math.isfinite(value) for value in coords):
                    continue
                object_order += 1
                rows.append(
                    (
                        object_order + 1,
                        [
                            _quantize((left + right) / 2.0),
                            _quantize((bottom + top) / 2.0),
                            _quantize(width),
                            _quantize(height),
                        ],
                    )
                )
        finally:
            page.close()
    except PdfAcquisitionError:
        raise
    except Exception as exc:
        raise PdfAcquisitionError(
            f"提取 PDF 矢量坐标失败 {target.name}: {exc}"
        ) from exc
    finally:
        document.close()
    anchor_parts = (f"page={page_index + 1}", "channel=vector")
    return analyze_table(
        Table(sheet="", rows=rows),
        document=str(target),
        source_label=target.name,
        anchor_parts=anchor_parts,
    )
