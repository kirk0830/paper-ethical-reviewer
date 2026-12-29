"""本地 pypdfium2 文本抽取与质量检测单元测试。"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from paper_ethical_reviewer.extract.base import (
    ExtractionError,
    ExtractionResult,
)
from paper_ethical_reviewer.extract.local import (
    LOCAL_BACKEND,
    LOCAL_EXTRACTOR_VERSION,
    LocalTextExtractor,
    _is_page_quality_ok,
)


def _load_pdf_factory() -> ModuleType:
    """从 fixtures 目录加载自造 PDF 工厂模块。

    Returns:
        已执行的 pdf_factory 模块。
    """
    path = Path(__file__).resolve().parents[1] / "fixtures" / "pdf_factory.py"
    spec = importlib.util.spec_from_file_location("pdf_factory", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载 pdf_factory")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_factory = _load_pdf_factory()


def _write(tmp_path: Path, name: str, data: bytes) -> Path:
    """把 PDF 字节写入临时目录并返回路径。

    Args:
        tmp_path: pytest 临时目录。
        name: 文件名。
        data: PDF 字节内容。

    Returns:
        写入后的文件路径。
    """
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _extract(tmp_path: Path, name: str, data: bytes) -> ExtractionResult:
    """写入并抽取一份自造 PDF。

    Args:
        tmp_path: pytest 临时目录。
        name: 文件名。
        data: PDF 字节内容。

    Returns:
        抽取结果。
    """
    path = _write(tmp_path, name, data)
    return LocalTextExtractor().extract(path)


def test_pages_and_anchors(tmp_path: Path) -> None:
    """多页文档页数、页码锚点顺序与后端字段正确。"""
    result = _extract(tmp_path, "multi.pdf", _factory.multi_page_pdf())
    assert result.pages == 2
    assert result.backend == LOCAL_BACKEND == "pypdfium2"
    assert result.backend_version == LOCAL_EXTRACTOR_VERSION == "1"
    assert result.quality_ok is True
    assert result.warnings == ()
    markdown = result.markdown
    anchor_one = markdown.index("<!-- page: 1 -->")
    page_one = markdown.index("Page one first line enough text.")
    anchor_two = markdown.index("<!-- page: 2 -->")
    page_two = markdown.index("Page two first line enough text.")
    assert anchor_one < page_one < anchor_two < page_two


def test_single_column_reading_order(tmp_path: Path) -> None:
    """单栏页面按自上而下顺序输出。"""
    result = _extract(tmp_path, "single.pdf", _factory.single_column_pdf())
    markdown = result.markdown
    first = markdown.index("First line of the single column page.")
    second = markdown.index("Second line follows after the first.")
    third = markdown.index("Third line ends the page content.")
    assert first < second < third
    assert result.quality_ok is True


def test_inline_word_gap_joined_with_space(tmp_path: Path) -> None:
    """同一行内分立的文本操作按坐标合并并补空格。"""
    page = _factory.PageSpec(
        ops=(
            _factory.TextOp(72, 720, "Split"),
            _factory.TextOp(130, 720, "words"),
            _factory.TextOp(72, 704, "Second line contains more text."),
        )
    )
    data = _factory.build_pdf([page])
    result = _extract(tmp_path, "gap.pdf", data)
    assert "Split words" in result.markdown
    assert "Splitwords" not in result.markdown


def test_two_column_reading_order(tmp_path: Path) -> None:
    """双栏页面左栏先于右栏，跨栏标题在最前且不跨栏拼接。"""
    result = _extract(tmp_path, "two.pdf", _factory.two_column_pdf())
    markdown = result.markdown
    title_pos = markdown.index(
        "A Wide Title Spanning Both Columns Across The Page"
    )
    left_positions = [
        markdown.index(f"Left column alpha line {word}.")
        for word in ("one", "two", "three", "four")
    ]
    right_positions = [
        markdown.index(f"Right column beta line {word}.")
        for word in ("one", "two", "three", "four")
    ]
    assert title_pos < min(left_positions)
    assert max(left_positions) < min(right_positions)
    assert left_positions == sorted(left_positions)
    assert right_positions == sorted(right_positions)
    for line in markdown.splitlines():
        assert not ("Left column" in line and "Right column" in line)
        assert not ("Title Spanning" in line and "Left column" in line)
    assert result.quality_ok is True


def test_two_column_same_y_not_merged(tmp_path: Path) -> None:
    """左右两栏同一 y 的行不得拼成一行。"""
    result = _extract(tmp_path, "two.pdf", _factory.two_column_pdf())
    lines = result.markdown.splitlines()
    assert "Left column alpha line one." in lines
    assert "Right column beta line one." in lines
    for line in lines:
        if "Left column alpha line one." in line:
            assert "Right column beta line one." not in line


def test_no_text_page_quality_failed(tmp_path: Path) -> None:
    """无文本层页面质量不合格且告警含页码。"""
    result = _extract(tmp_path, "blank.pdf", _factory.no_text_pdf())
    assert result.pages == 1
    assert result.quality_ok is False
    assert result.warnings == ("low_text_pages: 1",)
    assert "<!-- page: 1 -->" in result.markdown


def test_blank_second_page_warns_page_two(tmp_path: Path) -> None:
    """混合文档中仅第二页无文本时告警页码为 2。"""
    result = _extract(tmp_path, "mixed.pdf", _factory.text_and_blank_pdf())
    assert result.pages == 2
    assert result.quality_ok is False
    assert result.warnings == ("low_text_pages: 2",)
    assert "first page has enough text." in result.markdown.lower()
    assert "<!-- page: 2 -->" in result.markdown


def test_garbled_page_quality_failed(tmp_path: Path) -> None:
    """替换字符占比超标的乱码页判为不合格。"""
    result = _extract(tmp_path, "garbled.pdf", _factory.garbled_pdf())
    assert result.quality_ok is False
    assert result.warnings == ("low_text_pages: 1",)
    assert result.markdown.count("\ufffd") >= 30


def test_unicode_text_preserved(tmp_path: Path) -> None:
    """中文文本经 ToUnicode 映射后可完整抽取。"""
    result = _extract(tmp_path, "unicode.pdf", _factory.unicode_pdf())
    assert "中文文本应当保留：第一行包含足够多的汉字。" in result.markdown
    assert "第二行中文内容同样需要被完整抽取。" in result.markdown
    assert result.quality_ok is True


def test_broken_pdf_raises_extraction_error(tmp_path: Path) -> None:
    """损坏 PDF 抛出 ExtractionError，消息包含文件名。"""
    path = _write(tmp_path, "broken.pdf", _factory.broken_pdf())
    with pytest.raises(ExtractionError) as exc_info:
        LocalTextExtractor().extract(path)
    assert "broken.pdf" in str(exc_info.value)


def test_missing_pdf_raises_extraction_error(tmp_path: Path) -> None:
    """不存在的 PDF 抛出 ExtractionError，消息包含文件名。"""
    path = tmp_path / "missing.pdf"
    with pytest.raises(ExtractionError) as exc_info:
        LocalTextExtractor().extract(path)
    assert "missing.pdf" in str(exc_info.value)


def test_page_quality_thresholds() -> None:
    """质量检测阈值：字符数、替换字符占比与控制字符占比。"""
    assert _is_page_quality_ok("Valid text with more than twenty chars.")
    assert not _is_page_quality_ok("too short")
    assert not _is_page_quality_ok("x" * 19)
    assert _is_page_quality_ok("x" * 20)
    replacement = "x" * 19 + "\ufffd"
    assert _is_page_quality_ok(replacement)
    assert not _is_page_quality_ok("x" * 18 + "\ufffd" * 2)
    control = "x" * 19 + "\x01"
    assert _is_page_quality_ok(control)
    assert not _is_page_quality_ok("x" * 18 + "\x01\x01")
