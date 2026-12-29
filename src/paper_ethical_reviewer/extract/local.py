r"""本地 PDF 文本层抽取：pypdfium2 读取、读序重排与逐页质量检测。

读序重排规则：
- 以字符包围盒的底边作为基线，将基线差不超过
  ``LINE_Y_TOLERANCE_FACTOR`` 倍中位字高（且不小于
  ``MIN_LINE_Y_TOLERANCE``）的字符归为同一行，避免带下伸部的字母被
  拆到下一行；行内按横坐标升序排列，词间空隙大于
  ``WORD_GAP_FACTOR`` 倍中位字高（且不小于 ``MIN_WORD_GAP``）时补
  空格。
- 同一行内若字符间水平空隙大于 ``SEGMENT_GAP_FACTOR`` 倍中位字高
  （且不小于 ``MIN_SEGMENT_GAP``），切成多个行段，避免把左右栏同一
  基线的行拼成一行。
- 双栏判定：以页面宽度的 ``COLUMN_SPLIT_FRACTION`` 处为中线，中线圈
  出半宽为页面宽度 ``GUTTER_HALF_FRACTION`` 的栏间空白带；不与空白带
  重叠的行段按左/右归类，越过空白带的行段视为跨栏行（如标题）。当左、
  右两侧各含至少 ``MIN_COLUMN_CHARS`` 个非空白字符且各有至少
  ``MIN_COLUMN_LINES`` 个行段时，判定为双栏页面。
- 双栏输出：按自上而下扫描行，遇到跨栏行时先输出此前累积的整栏内容
  （左栏全部在前、右栏全部在后），再输出跨栏行本身；跨栏行不会被插入
  栏内造成错序。
- 单栏输出：按自上而下、同一行自左向右输出。
- 每页输出页码锚点 ``<!-- page: N -->``（N 从 1 开始），锚点后接该页
  文本，页与页之间以空行分隔。

逐页质量检测阈值（相对非空白字符数计算比例）：
- 去空白后字符数小于 ``MIN_TEXT_CHARS`` 判为不合格；
- ``\ufffd`` 占比大于 ``MAX_REPLACEMENT_RATIO`` 判为不合格；
- 除空白外的控制字符（Unicode 类别 ``Cc``）占比大于
  ``MAX_CONTROL_RATIO`` 判为不合格。

任一项不合格即 ``quality_ok=False``，不合格页页码以
``"low_text_pages: 2,3"`` 形式写入 ``warnings``。
"""

from __future__ import annotations

import statistics
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium

from paper_ethical_reviewer.extract.base import (
    ExtractionError,
    ExtractionResult,
)

LOCAL_BACKEND = "pypdfium2"
LOCAL_EXTRACTOR_VERSION = "1"

PAGE_ANCHOR_TEMPLATE = "<!-- page: {page} -->"
MIN_TEXT_CHARS = 20
MAX_REPLACEMENT_RATIO = 0.05
MAX_CONTROL_RATIO = 0.05
COLUMN_SPLIT_FRACTION = 0.5
GUTTER_HALF_FRACTION = 0.02
MIN_COLUMN_CHARS = 20
MIN_COLUMN_LINES = 2
LINE_Y_TOLERANCE_FACTOR = 0.5
MIN_LINE_Y_TOLERANCE = 2.0
SEGMENT_GAP_FACTOR = 2.0
MIN_SEGMENT_GAP = 12.0
WORD_GAP_FACTOR = 0.5
MIN_WORD_GAP = 2.0

_REPLACEMENT_CHAR = "\ufffd"


@dataclass(frozen=True)
class _Glyph:
    """单个字符及其包围盒。

    Attributes:
        text: 字符文本。
        left: 左边界横坐标。
        bottom: 底边纵坐标（基线附近）。
        right: 右边界横坐标。
        top: 顶边纵坐标。
    """

    text: str
    left: float
    bottom: float
    right: float
    top: float

    @property
    def height(self) -> float:
        """字符包围盒高度，非负。"""
        return max(0.0, self.top - self.bottom)


@dataclass(frozen=True)
class _LineSegment:
    """同一基线上的一段落（可能是一个栏内行或跨栏行）。

    Attributes:
        text: 合并后的行文本。
        left: 左边界横坐标。
        right: 右边界横坐标。
        baseline: 基线纵坐标。
    """

    text: str
    left: float
    right: float
    baseline: float


@dataclass(frozen=True)
class _Row:
    """同一基线上的全部行段，按从左到右排列。

    Attributes:
        baseline: 基线纵坐标。
        segments: 行段元组。
    """

    baseline: float
    segments: tuple[_LineSegment, ...]

    def text(self) -> str:
        """将本行各段以单个空格拼接为文本。"""
        return " ".join(seg.text for seg in self.segments if seg.text)


def _extract_glyphs(textpage: pdfium.PdfTextPage) -> list[_Glyph]:
    """从 pypdfium2 文本页对象逐字符读取文本与包围盒。

    Args:
        textpage: ``PdfTextPage`` 实例。

    Returns:
        跳过换行字符后的字符列表，顺序与 PDFium 文本顺序一致。
    """
    glyphs: list[_Glyph] = []
    count = textpage.count_chars()
    for index in range(count):
        char = textpage.get_text_range(index, 1)
        if not char or char in "\r\n":
            continue
        left, bottom, right, top = textpage.get_charbox(index)
        glyphs.append(
            _Glyph(
                text=char,
                left=float(left),
                bottom=float(bottom),
                right=float(right),
                top=float(top),
            )
        )
    return glyphs


def _median_glyph_height(glyphs: list[_Glyph]) -> float:
    """计算有效字符包围盒高度的中位数。

    Args:
        glyphs: 字符列表。

    Returns:
        高度中位数；不存在正高度字符时返回 0.0。
    """
    heights = sorted(glyph.height for glyph in glyphs if glyph.height > 0.1)
    if not heights:
        return 0.0
    return float(statistics.median(heights))


def _join_glyphs(glyphs: list[_Glyph], word_gap: float) -> str:
    """按横坐标顺序把同段字符合并为文本。

    Args:
        glyphs: 同一行段内的字符，需按横坐标升序。
        word_gap: 判定词间空隙的阈值（单位为 PDF 点）。

    Returns:
        合并后的文本，空白折叠为单个空格，首尾空白去除。
    """
    parts: list[str] = []
    prev_right: float | None = None
    pending_space = False
    for glyph in glyphs:
        char = glyph.text
        if char.isspace():
            if parts:
                pending_space = True
            continue
        if (
            parts
            and prev_right is not None
            and glyph.left - prev_right > word_gap
        ):
            pending_space = True
        if pending_space and parts:
            parts.append(" ")
        parts.append(char)
        prev_right = glyph.right
        pending_space = False
    return "".join(parts).strip()


def _build_rows(
    glyphs: list[_Glyph],
    word_gap: float,
    segment_gap: float,
    line_tolerance: float,
) -> list[_Row]:
    """把字符按基线分行，并在大水平空隙处切分为行段。

    Args:
        glyphs: 字符列表。
        word_gap: 行内词间空隙阈值。
        segment_gap: 行段切分阈值。
        line_tolerance: 同一行基线的容差。

    Returns:
        自上而下排列的行列表。
    """
    if not glyphs:
        return []
    ordered = sorted(glyphs, key=lambda g: (-g.bottom, g.left))
    raw_rows: list[list[_Glyph]] = []
    current: list[_Glyph] = [ordered[0]]
    current_bottom = ordered[0].bottom
    for glyph in ordered[1:]:
        if abs(current_bottom - glyph.bottom) <= line_tolerance:
            current.append(glyph)
        else:
            raw_rows.append(current)
            current = [glyph]
            current_bottom = glyph.bottom
    raw_rows.append(current)

    rows: list[_Row] = []
    for raw_row in raw_rows:
        ordered_row = sorted(raw_row, key=lambda g: (g.left, g.right))
        segment_groups: list[list[_Glyph]] = [[ordered_row[0]]]
        for glyph in ordered_row[1:]:
            prev = segment_groups[-1][-1]
            if glyph.left - prev.right > segment_gap:
                segment_groups.append([glyph])
            else:
                segment_groups[-1].append(glyph)
        baseline = max(glyph.bottom for glyph in raw_row)
        segments: list[_LineSegment] = []
        for group in segment_groups:
            text = _join_glyphs(group, word_gap)
            if not text:
                continue
            segments.append(
                _LineSegment(
                    text=text,
                    left=min(glyph.left for glyph in group),
                    right=max(glyph.right for glyph in group),
                    baseline=baseline,
                )
            )
        if segments:
            rows.append(_Row(baseline=baseline, segments=tuple(segments)))
    return rows


def _classify_segment(
    segment: _LineSegment,
    split: float,
    gutter_half: float,
) -> str:
    """按与栏间空白带的相对位置归类行段。

    Args:
        segment: 待归类行段。
        split: 页面中线横坐标。
        gutter_half: 栏间空白带半宽。

    Returns:
        ``"left"``、``"right"`` 或 ``"spanning"``。
    """
    left_bound = split - gutter_half
    right_bound = split + gutter_half
    if segment.right <= left_bound:
        return "left"
    if segment.left >= right_bound:
        return "right"
    return "spanning"


def _non_whitespace_count(text: str) -> int:
    """返回文本中非空白字符的数量。

    Args:
        text: 待统计文本。

    Returns:
        非空白字符个数。
    """
    return sum(1 for char in text if not char.isspace())


def _reorder_page_lines(
    rows: list[_Row],
    page_width: float,
) -> list[str]:
    """根据单栏或双栏版面重排页面行顺序。

    Args:
        rows: 自上而下的行列表。
        page_width: 页面宽度（PDF 点）。

    Returns:
        按阅读顺序排列的文本行列表。
    """
    split = page_width * COLUMN_SPLIT_FRACTION
    gutter_half = page_width * GUTTER_HALF_FRACTION
    classified: list[tuple[_Row, list[tuple[str, _LineSegment]]]] = []
    left_chars = 0
    right_chars = 0
    left_lines = 0
    right_lines = 0
    for row in rows:
        row_items: list[tuple[str, _LineSegment]] = []
        for segment in row.segments:
            kind = _classify_segment(segment, split, gutter_half)
            row_items.append((kind, segment))
            if kind == "left":
                left_chars += _non_whitespace_count(segment.text)
                left_lines += 1
            elif kind == "right":
                right_chars += _non_whitespace_count(segment.text)
                right_lines += 1
        classified.append((row, row_items))

    is_two_column = (
        left_chars >= MIN_COLUMN_CHARS
        and right_chars >= MIN_COLUMN_CHARS
        and left_lines >= MIN_COLUMN_LINES
        and right_lines >= MIN_COLUMN_LINES
    )
    if not is_two_column:
        return [row.text() for row in rows if row.text()]

    output: list[str] = []
    pending_left: list[str] = []
    pending_right: list[str] = []

    def flush_columns() -> None:
        """输出已累积的整栏内容：左栏在前、右栏在后。"""
        if pending_left:
            output.extend(pending_left)
            pending_left.clear()
        if pending_right:
            output.extend(pending_right)
            pending_right.clear()

    for row, row_items in classified:
        kinds = {kind for kind, _ in row_items}
        if "spanning" in kinds:
            flush_columns()
            row_text = row.text()
            if row_text:
                output.append(row_text)
            continue
        for kind, segment in row_items:
            if kind == "left":
                pending_left.append(segment.text)
            else:
                pending_right.append(segment.text)
    flush_columns()
    return output


def _extract_page_text(page: pdfium.PdfPage) -> str:
    """抽取单页并完成读序重排。

    Args:
        page: ``PdfPage`` 实例。

    Returns:
        重排后的页面文本；无文本层时为空字符串。
    """
    textpage = page.get_textpage()
    try:
        glyphs = _extract_glyphs(textpage)
        if not glyphs:
            return ""
        median_height = _median_glyph_height(glyphs)
        line_tolerance = max(
            MIN_LINE_Y_TOLERANCE,
            LINE_Y_TOLERANCE_FACTOR * median_height,
        )
        word_gap = max(MIN_WORD_GAP, WORD_GAP_FACTOR * median_height)
        segment_gap = max(
            MIN_SEGMENT_GAP,
            SEGMENT_GAP_FACTOR * median_height,
        )
        rows = _build_rows(
            glyphs,
            word_gap,
            segment_gap,
            line_tolerance,
        )
        page_width = float(page.get_size()[0])
        lines = _reorder_page_lines(rows, page_width)
        return "\n".join(lines)
    finally:
        textpage.close()


def _is_page_quality_ok(text: str) -> bool:
    """判断单页文本是否通过质量检测。

    Args:
        text: 页面文本。

    Returns:
        字符数、替换字符占比与控制字符占比均达标时返回 True。
    """
    non_whitespace = [char for char in text if not char.isspace()]
    total = len(non_whitespace)
    if total < MIN_TEXT_CHARS:
        return False
    replacement_ratio = text.count(_REPLACEMENT_CHAR) / total
    if replacement_ratio > MAX_REPLACEMENT_RATIO:
        return False
    control_count = sum(
        1 for char in non_whitespace if unicodedata.category(char) == "Cc"
    )
    control_ratio = control_count / total
    return control_ratio <= MAX_CONTROL_RATIO


class LocalTextExtractor:
    """使用 pypdfium2 直提文本层并重排的本地抽取器。

    Attributes:
        name: 后端名，恒为 ``"pypdfium2"``。
        version: 抽取器版本，逻辑变更时递增以失效缓存。
    """

    name = LOCAL_BACKEND
    version = LOCAL_EXTRACTOR_VERSION

    def extract(self, pdf_path: Path) -> ExtractionResult:
        """抽取 PDF 文本层并做逐页质量检测。

        Args:
            pdf_path: 待抽取的 PDF 文件路径。

        Returns:
            含页码锚点 Markdown、页数、后端信息、质量结论与告警的结果。

        Raises:
            ExtractionError: PDF 不存在、无法打开、加密、损坏或无页面。
        """
        path = Path(pdf_path)
        try:
            document = pdfium.PdfDocument(str(path))
        except Exception as exc:
            raise ExtractionError(
                f"无法打开 PDF 文件 {path.name}: {exc}"
            ) from exc
        try:
            page_count = len(document)
            if page_count <= 0:
                raise ExtractionError(f"PDF 文件不含任何页面: {path.name}")
            page_texts: list[str] = []
            for index in range(page_count):
                page = document.get_page(index)
                try:
                    page_texts.append(_extract_page_text(page))
                finally:
                    page.close()
        except ExtractionError:
            raise
        except Exception as exc:
            raise ExtractionError(
                f"抽取 PDF 文本失败 {path.name}: {exc}"
            ) from exc
        finally:
            document.close()

        failed_pages = [
            page_number
            for page_number, text in enumerate(page_texts, start=1)
            if not _is_page_quality_ok(text)
        ]
        chunks: list[str] = []
        for page_number, text in enumerate(page_texts, start=1):
            anchor = PAGE_ANCHOR_TEMPLATE.format(page=page_number)
            chunks.append(f"{anchor}\n{text}")
        markdown = "\n\n".join(chunks)
        warnings: tuple[str, ...] = ()
        if failed_pages:
            joined = ",".join(str(page) for page in failed_pages)
            warnings = (f"low_text_pages: {joined}",)
        return ExtractionResult(
            markdown=markdown,
            pages=page_count,
            backend=LOCAL_BACKEND,
            backend_version=LOCAL_EXTRACTOR_VERSION,
            quality_ok=not failed_pages,
            warnings=warnings,
        )
