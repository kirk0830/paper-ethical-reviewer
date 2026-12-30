"""报告导出命名与写入逻辑单元测试（ADR-0017 §4）。"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import pytest

from paper_ethical_reviewer.discover import discover_papers
from paper_ethical_reviewer.pipeline import export_report_markdown

_FIXED_NOW = datetime(2026, 12, 30, 9, 5, 7)
_FIXED_STAMP = "20261230-090507"


def _write_pdf(path: Path, content: str) -> Path:
    """写入仅用于 discover 占位的假 PDF 文件。

    Args:
        path: 目标路径，父目录不存在时自动创建。
        content: 文件文本内容。

    Returns:
        写入后的文件路径。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _make_report_dir(tmp_path: Path, paper_id: str) -> Path:
    """在临时目录创建含 report.md 与 report.json 的留底报告目录。

    Args:
        tmp_path: pytest 临时目录。
        paper_id: 论文标识。

    Returns:
        留底报告目录路径。
    """
    report_dir = tmp_path / "reports" / paper_id
    report_dir.mkdir(parents=True)
    (report_dir / "report.md").write_text("# 报告正文\n", encoding="utf-8")
    (report_dir / "report.json").write_text("{}", encoding="utf-8")
    return report_dir


def test_export_in_place_uses_folder_prefix_and_timestamp(
    tmp_path: Path,
) -> None:
    """目录模式：写入源文件夹，文件名为固定前缀加本地时间戳。"""
    folder = tmp_path / "My Paper"
    _write_pdf(folder / "main.pdf", "%PDF main")
    _write_pdf(folder / "supporting_information.pdf", "%PDF si")
    paper = discover_papers([folder])[0]
    report_dir = _make_report_dir(tmp_path, paper.paper_id)
    exported = export_report_markdown(
        report_dir,
        paper,
        in_place=True,
        now=_FIXED_NOW,
    )
    expected = folder / f"paper-ethical-review-{_FIXED_STAMP}.md"
    assert exported == expected.resolve()
    assert exported.read_text(encoding="utf-8") == "# 报告正文\n"
    assert exported.parent == folder.resolve()
    assert not (folder / "report.json").exists()
    assert not (folder / "llm_raw.txt").exists()


def test_export_single_file_uses_sanitized_stem_and_export_dir(
    tmp_path: Path,
) -> None:
    """单文件模式：写入导出目录，文件名以安全化正文 stem 为前缀。"""
    pdf = _write_pdf(tmp_path / "My Paper.pdf", "%PDF main")
    paper = discover_papers([pdf])[0]
    report_dir = _make_report_dir(tmp_path, paper.paper_id)
    export_dir = tmp_path / "exports" / "nested"
    exported = export_report_markdown(
        report_dir,
        paper,
        export_dir=export_dir,
        now=_FIXED_NOW,
    )
    expected = (
        export_dir.resolve() / f"My_Paper-ethical-review-{_FIXED_STAMP}.md"
    )
    assert exported == expected
    assert exported.read_text(encoding="utf-8") == "# 报告正文\n"
    assert [item.name for item in export_dir.iterdir()] == [expected.name]


def test_export_single_file_keeps_unicode_stem(tmp_path: Path) -> None:
    """单文件模式：中文与空白经 discover 安全化规则处理后保留 Unicode。"""
    pdf = _write_pdf(tmp_path / "论文 草稿.pdf", "%PDF cn")
    paper = discover_papers([pdf])[0]
    report_dir = _make_report_dir(tmp_path, paper.paper_id)
    exported = export_report_markdown(
        report_dir,
        paper,
        export_dir=tmp_path / "out",
        now=_FIXED_NOW,
    )
    assert exported.name == f"论文_草稿-ethical-review-{_FIXED_STAMP}.md"


def test_export_conflict_appends_numeric_suffix(tmp_path: Path) -> None:
    """同名冲突依次追加 -2、-3 后缀，内容保持一致。"""
    pdf = _write_pdf(tmp_path / "paper.pdf", "%PDF main")
    paper = discover_papers([pdf])[0]
    report_dir = _make_report_dir(tmp_path, paper.paper_id)
    export_dir = tmp_path / "out"
    first = export_report_markdown(
        report_dir, paper, export_dir=export_dir, now=_FIXED_NOW
    )
    second = export_report_markdown(
        report_dir, paper, export_dir=export_dir, now=_FIXED_NOW
    )
    third = export_report_markdown(
        report_dir, paper, export_dir=export_dir, now=_FIXED_NOW
    )
    base = f"paper-ethical-review-{_FIXED_STAMP}"
    assert first.name == f"{base}.md"
    assert second.name == f"{base}-2.md"
    assert third.name == f"{base}-3.md"
    assert all(
        path.read_text(encoding="utf-8") == "# 报告正文\n"
        for path in (first, second, third)
    )


def test_export_in_place_conflict_uses_suffix(tmp_path: Path) -> None:
    """目录模式同秒重跑时同样追加 -2 后缀。"""
    folder = tmp_path / "paper-1"
    _write_pdf(folder / "main.pdf", "%PDF main")
    paper = discover_papers([folder])[0]
    report_dir = _make_report_dir(tmp_path, paper.paper_id)
    first = export_report_markdown(
        report_dir, paper, in_place=True, now=_FIXED_NOW
    )
    second = export_report_markdown(
        report_dir, paper, in_place=True, now=_FIXED_NOW
    )
    assert first.name == f"paper-ethical-review-{_FIXED_STAMP}.md"
    assert second.name == f"paper-ethical-review-{_FIXED_STAMP}-2.md"


def test_export_default_now_matches_timestamp_format(tmp_path: Path) -> None:
    """未显式传入时间时使用当前本地时间，格式为 YYYYMMDD-HHMMSS。"""
    pdf = _write_pdf(tmp_path / "paper.pdf", "%PDF main")
    paper = discover_papers([pdf])[0]
    report_dir = _make_report_dir(tmp_path, paper.paper_id)
    exported = export_report_markdown(
        report_dir, paper, export_dir=tmp_path / "out"
    )
    assert re.fullmatch(
        r"paper-ethical-review-\d{8}-\d{6}\.md",
        exported.name,
    )


def test_export_requires_export_dir_for_single_mode(tmp_path: Path) -> None:
    """单文件模式缺少导出目录时抛出 ValueError。"""
    pdf = _write_pdf(tmp_path / "paper.pdf", "%PDF main")
    paper = discover_papers([pdf])[0]
    report_dir = _make_report_dir(tmp_path, paper.paper_id)
    with pytest.raises(ValueError, match="导出目录"):
        export_report_markdown(report_dir, paper)


def test_export_missing_report_md_raises_oserror(tmp_path: Path) -> None:
    """留底报告缺少 report.md 时抛 OSError 且不创建导出目录。"""
    pdf = _write_pdf(tmp_path / "paper.pdf", "%PDF main")
    paper = discover_papers([pdf])[0]
    report_dir = tmp_path / "reports" / paper.paper_id
    report_dir.mkdir(parents=True)
    export_dir = tmp_path / "out"
    with pytest.raises(OSError):
        export_report_markdown(report_dir, paper, export_dir=export_dir)
    assert not export_dir.exists()
