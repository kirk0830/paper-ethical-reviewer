"""取证数值获取第一通道：SI/数据文件（xlsx/csv/txt）直读。

纯函数式读取：只读文件内容，不写文件、不访问网络。每个数值列产出
一条 ``CandidateSequence``，``location`` 编码文件/工作表/列/行范围/
打印精度锚点，供上层集成与复现包定位。
"""

from __future__ import annotations

import csv
import decimal
import math
from dataclasses import dataclass
from pathlib import Path

from paper_ethical_reviewer.forensics.schema import (
    MAX_POINTS,
    CandidateSequence,
)

SUPPORTED_SUFFIXES = frozenset({".xlsx", ".csv", ".txt"})
MIN_NUMERIC_RATIO = 0.8
MIN_COLUMN_LENGTH = 8
_MAX_PRECISION = 17

CellValue = object


class DataAcquisitionError(ValueError):
    """数据文件缺失、不可读或内容损坏。"""


class UnsupportedFileTypeError(DataAcquisitionError):
    """数据文件后缀不在本通道支持范围内。"""


@dataclass(frozen=True)
class AcquiredSequence:
    """一条直读得到的候选数值序列及其来源元数据。

    Attributes:
        sequence: 候选数值序列（含 document/location 锚点）。
        precision: 推断的打印小数位数。
        sheet: 工作表名（xlsx 专用，其余为空串）。
        column_ref: 列号锚点（xlsx 为列字母，csv/txt 为 1 起列号）。
        column_name: 列名（表头文本；无表头时为空串）。
        first_row: 序列首值所在行号（1 起，含表头行计号）。
        last_row: 序列末值所在行号（1 起）。
    """

    sequence: CandidateSequence
    precision: int
    sheet: str = ""
    column_ref: str = ""
    column_name: str = ""
    first_row: int = 1
    last_row: int = 1


@dataclass(frozen=True)
class AcquisitionResult:
    """一次数据文件直读的汇总结果。

    Attributes:
        path: 被读取的数据文件路径。
        suffix: 规范化后的文件后缀（小写）。
        sequences: 提取出的全部候选序列（按工作表、列序排列）。
    """

    path: Path
    suffix: str
    sequences: tuple[AcquiredSequence, ...]


@dataclass(frozen=True)
class Table:
    """二维原始单元格表：每行为 ``(行号, 单元格列表)``。

    Attributes:
        sheet: 工作表名（非 xlsx 为空串）。
        rows: 非空行及其 1 起行号。
    """

    sheet: str
    rows: list[tuple[int, list[CellValue]]]


def _parse_number(raw: CellValue) -> float | None:
    """把原始单元格解析为有限浮点数。

    Args:
        raw: 原始单元格值（数值、字符串或其它对象）。

    Returns:
        有限浮点数；无法解析、布尔、空串或非有限值时返回 None。
    """
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        try:
            value = float(raw)
        except (OverflowError, ValueError):
            return None
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            value = float(text)
        except ValueError:
            return None
    else:
        return None
    if not math.isfinite(value):
        return None
    return value


def _decimal_places(raw: CellValue) -> int:
    """估算单个原始数值的打印小数位数。

    Args:
        raw: 原始单元格值（数值或字符串）。

    Returns:
        小数位数（0 至 17）；无法解析时返回 0。
    """
    if isinstance(raw, bool):
        return 0
    if isinstance(raw, int):
        return 0
    if isinstance(raw, str):
        text = raw.strip()
    elif isinstance(raw, float):
        text = repr(raw)
    else:
        return 0
    if not text:
        return 0
    try:
        exponent = decimal.Decimal(text).as_tuple().exponent
    except decimal.InvalidOperation:
        return 0
    if not isinstance(exponent, int):
        return 0
    return min(max(0, -exponent), _MAX_PRECISION)


def _is_empty_cell(raw: CellValue) -> bool:
    """判断单元格是否为空（None 或空白字符串）。

    Args:
        raw: 原始单元格值。

    Returns:
        为空时返回 True。
    """
    if raw is None:
        return True
    return isinstance(raw, str) and not raw.strip()


def _format_location(
    *,
    file_name: str,
    sheet: str,
    column_ref: str,
    column_name: str,
    first_row: int,
    last_row: int,
    precision: int,
    anchor_parts: tuple[str, ...] = (),
) -> str:
    """拼接可溯源的 ``location`` 锚点字符串。

    Args:
        file_name: 数据文件名。
        sheet: 工作表名（无则空串）。
        column_ref: 列号锚点。
        column_name: 列名（无则空串）。
        first_row: 首值行号（1 起）。
        last_row: 末值行号（1 起）。
        precision: 推断的打印小数位。
        anchor_parts: 追加在 ``file`` 之后的附加锚点片段（如
            ``table=1``、``page=2``）。

    Returns:
        形如 ``file=...;sheet=...;column=...;rows=...;precision=...``
        的定位字符串。
    """
    parts = [f"file={file_name}", *anchor_parts]
    if sheet:
        parts.append(f"sheet={sheet}")
    parts.append(f"column={column_ref}")
    if column_name:
        parts.append(f"column_name={column_name}")
    parts.append(f"rows={first_row}-{last_row}")
    parts.append(f"precision={precision}")
    return ";".join(parts)


def analyze_table(
    table: Table,
    *,
    document: str,
    source_label: str,
    anchor_parts: tuple[str, ...] = (),
) -> list[AcquiredSequence]:
    """从二维表中检测数值列并构造候选序列。

    复用同一套数值列检测逻辑，允许调用方自定义 ``document`` 与
    ``location`` 锚点片段（供 SI 文件、Markdown 表格、矢量坐标等通道
    共用）。

    Args:
        table: 原始单元格表。
        document: 写入候选序列 ``document`` 字段的文档标识。
        source_label: 写入 ``file=`` 锚点片段的来源名。
        anchor_parts: 追加在 ``file=`` 之后的锚点片段。

    Returns:
        每条合格数值列对应的 ``AcquiredSequence`` 列表。
    """
    width = 0
    for _, cells in table.rows:
        width = max(width, len(cells))
    results: list[AcquiredSequence] = []
    for column_index in range(width):
        entries: list[tuple[int, CellValue]] = []
        for row_no, cells in table.rows:
            if column_index >= len(cells):
                continue
            raw = cells[column_index]
            if _is_empty_cell(raw):
                continue
            entries.append((row_no, raw))
        if not entries:
            continue
        column_name = ""
        data_entries = entries
        first_raw = entries[0][1]
        if _parse_number(first_raw) is None:
            column_name = " ".join(str(first_raw).split())
            data_entries = entries[1:]
        if not data_entries:
            continue
        parsed: list[tuple[int, float, CellValue]] = []
        for row_no, raw in data_entries:
            value = _parse_number(raw)
            if value is not None:
                parsed.append((row_no, value, raw))
        ratio = len(parsed) / len(data_entries)
        if len(parsed) < MIN_COLUMN_LENGTH:
            continue
        if ratio < MIN_NUMERIC_RATIO:
            continue
        kept = parsed[:MAX_POINTS]
        values = [value for _, value, _ in kept]
        if min(values) == max(values):
            continue
        first_row = kept[0][0]
        last_row = kept[-1][0]
        precision = max(_decimal_places(raw) for _, _, raw in kept)
        if table.sheet:
            column_ref = _xlsx_column_letter(column_index + 1)
        else:
            column_ref = str(column_index + 1)
        location = _format_location(
            file_name=source_label,
            sheet="",
            column_ref=column_ref,
            column_name=column_name,
            first_row=first_row,
            last_row=last_row,
            precision=precision,
            anchor_parts=anchor_parts,
        )
        sequence = CandidateSequence(
            values=values,
            document=document,
            location=location,
        )
        results.append(
            AcquiredSequence(
                sequence=sequence,
                precision=precision,
                sheet=table.sheet,
                column_ref=column_ref,
                column_name=column_name,
                first_row=first_row,
                last_row=last_row,
            )
        )
    return results


def _analyze_table(
    table: Table,
    *,
    path: Path,
) -> list[AcquiredSequence]:
    """从二维表中检测数值列并构造候选序列（SI 文件缺省锚点）。

    Args:
        table: 原始单元格表。
        path: 数据文件路径（用于 document/location 锚点）。

    Returns:
        每条合格数值列对应的 ``AcquiredSequence`` 列表。
    """
    anchor_parts: tuple[str, ...] = ()
    if table.sheet:
        anchor_parts = (f"sheet={table.sheet}",)
    return analyze_table(
        table,
        document=str(path),
        source_label=path.name,
        anchor_parts=anchor_parts,
    )


def _xlsx_column_letter(index: int) -> str:
    """把 1 起列号转换为 Excel 列字母。

    Args:
        index: 1 起列号。

    Returns:
        列字母（如 1 -> ``A``、27 -> ``AA``）。
    """
    letters = ""
    current = index
    while current > 0:
        current, remainder = divmod(current - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return letters


def _read_xlsx_tables(path: Path) -> list[Table]:
    """用 openpyxl（read_only/data_only）读取工作簿全部工作表。

    Args:
        path: xlsx 文件路径。

    Returns:
        每个工作表一张 ``Table``。

    Raises:
        DataAcquisitionError: 文件损坏或无法作为 xlsx 解析。
    """
    import openpyxl

    try:
        workbook = openpyxl.load_workbook(
            path,
            read_only=True,
            data_only=True,
        )
    except Exception as exc:
        raise DataAcquisitionError(f"无法读取 xlsx 文件: {path.name}") from exc
    tables: list[Table] = []
    try:
        for sheet in workbook.worksheets:
            rows: list[tuple[int, list[CellValue]]] = []
            for row_no, row in enumerate(
                sheet.iter_rows(values_only=True),
                start=1,
            ):
                cells = list(row)
                while cells and _is_empty_cell(cells[-1]):
                    cells.pop()
                if not cells:
                    continue
                rows.append((row_no, cells))
            tables.append(Table(sheet=sheet.title, rows=rows))
    except Exception as exc:
        raise DataAcquisitionError(
            f"读取 xlsx 工作表失败: {path.name}"
        ) from exc
    finally:
        workbook.close()
    return tables


def _read_csv_table(path: Path) -> Table:
    """用标准库 csv 读取逗号分隔表。

    Args:
        path: csv 文件路径。

    Returns:
        单个 ``Table``（sheet 为空串）。

    Raises:
        DataAcquisitionError: 文件无法打开或解码读取。
    """
    rows: list[tuple[int, list[CellValue]]] = []
    try:
        with path.open(
            "r",
            encoding="utf-8-sig",
            errors="replace",
            newline="",
        ) as handle:
            for row_no, record in enumerate(csv.reader(handle), start=1):
                cells = [cell.strip() for cell in record]
                while cells and _is_empty_cell(cells[-1]):
                    cells.pop()
                if not cells:
                    continue
                rows.append((row_no, cells))
    except OSError as exc:
        raise DataAcquisitionError(f"无法读取 csv 文件: {path.name}") from exc
    return Table(sheet="", rows=rows)


def _read_txt_table(path: Path) -> Table:
    """读取空白或逗号分列的纯文本表。

    Args:
        path: txt 文件路径。

    Returns:
        单个 ``Table``（sheet 为空串，行号为原始行号）。

    Raises:
        DataAcquisitionError: 文件无法打开或读取。
    """
    rows: list[tuple[int, list[CellValue]]] = []
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        raise DataAcquisitionError(f"无法读取 txt 文件: {path.name}") from exc
    for line_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        if "," in stripped:
            cells = [item.strip() for item in stripped.split(",")]
        else:
            cells = stripped.split()
        while cells and _is_empty_cell(cells[-1]):
            cells.pop()
        if not cells:
            continue
        rows.append((line_no, cells))
    return Table(sheet="", rows=rows)


def acquire_data_file(path: Path) -> AcquisitionResult:
    """按后缀直读数据文件并返回候选序列及元数据。

    Args:
        path: 数据文件路径；后缀大小写不敏感，支持 xlsx/csv/txt。

    Returns:
        含全部候选序列及 precision/锚点元数据的 ``AcquisitionResult``；
        空文件、纯文本文件或无数值列时 ``sequences`` 为空元组。

    Raises:
        UnsupportedFileTypeError: 后缀不在 xlsx/csv/txt 范围内。
        DataAcquisitionError: 文件不存在、不可读或损坏。
    """
    target = Path(path)
    suffix = target.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        shown = suffix if suffix else "<无>"
        raise UnsupportedFileTypeError(f"不支持的数据文件后缀: {shown}")
    if not target.is_file():
        raise DataAcquisitionError(f"数据文件不存在: {target.name}")
    if suffix == ".xlsx":
        tables = _read_xlsx_tables(target)
    elif suffix == ".csv":
        tables = [_read_csv_table(target)]
    else:
        tables = [_read_txt_table(target)]
    acquired: list[AcquiredSequence] = []
    for table in tables:
        acquired.extend(_analyze_table(table, path=target))
    return AcquisitionResult(
        path=target,
        suffix=suffix,
        sequences=tuple(acquired),
    )


def extract_from_data_file(path: Path) -> list[CandidateSequence]:
    """从 SI/数据文件直读候选数值序列列表。

    Args:
        path: 数据文件路径；后缀大小写不敏感，支持 xlsx/csv/txt。

    Returns:
        候选数值序列列表（每条约对应一个合格数值列）；无数值列时
        返回空列表。

    Raises:
        UnsupportedFileTypeError: 后缀不在 xlsx/csv/txt 范围内。
        DataAcquisitionError: 文件不存在、不可读或损坏。
    """
    result = acquire_data_file(path)
    return [item.sequence for item in result.sequences]
