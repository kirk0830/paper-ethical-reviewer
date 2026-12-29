"""报告写出与 Markdown 渲染单元测试。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from paper_ethical_reviewer.discover import DocumentSpec, PaperSpec
from paper_ethical_reviewer.llm.schema import (
    Evidence,
    Issue,
    ReviewResult,
    Verdict,
)
from paper_ethical_reviewer.report import (
    SCHEMA_VERSION,
    render_markdown,
    write_report,
)

_PROMPT_HASH = "f" * 64


def _paper(tmp_path: Path) -> PaperSpec:
    """构造含正文与 SI 的 PaperSpec（文件无需真实存在）。

    Args:
        tmp_path: pytest 临时目录。

    Returns:
        论文规格。
    """
    nested = tmp_path / "nested"
    documents = (
        DocumentSpec(
            path=nested / "main.pdf",
            role="main",
            sha256="a" * 64,
        ),
        DocumentSpec(
            path=nested / "supporting.pdf",
            role="si",
            sha256="b" * 64,
        ),
    )
    return PaperSpec(
        paper_id="paper_12345678",
        source_name="paper",
        documents=documents,
    )


def _issue(
    title: str,
    severity: str,
    *,
    quote: str = "逐字引文片段",
    location: str = "p.5 Fig.3",
) -> Issue:
    """构造一条合法问题。

    Args:
        title: 问题标题。
        severity: 严重度。
        quote: 证据引文。
        location: 证据位置。

    Returns:
        Issue 实例。
    """
    return Issue(
        category="data",
        severity=severity,
        title=title,
        description=f"{title}的描述",
        evidence=[
            Evidence(
                document="main.pdf",
                location=location,
                quote=quote,
            )
        ],
        rationale=f"{title}的理由",
        suggestion=f"{title}的建议",
    )


def _result(issues: list[Issue]) -> ReviewResult:
    """构造审查结果。

    Args:
        issues: 问题列表。

    Returns:
        ReviewResult 实例。
    """
    return ReviewResult(
        verdict=Verdict(risk_level="high", summary="总体风险较高"),
        issues=issues,
    )


def _run_meta() -> dict[str, Any]:
    """构造运行元信息。

    Returns:
        运行元信息字典。
    """
    return {
        "model": "test-model",
        "reasoning_effort": "high",
        "prompt_sha256": _PROMPT_HASH,
        "mode": "single",
        "usage": {"prompt_tokens": 120, "completion_tokens": 45},
        "duration_s": 1.234,
        "extraction": [
            {
                "file": "main.pdf",
                "backend": "pypdfium2",
                "cache_hit": False,
                "pages": 8,
                "quality_ok": True,
            },
            {
                "file": "supporting.pdf",
                "backend": "mineru-api",
                "cache_hit": True,
                "pages": 3,
                "quality_ok": True,
            },
        ],
    }


def test_write_report_creates_three_files(tmp_path: Path) -> None:
    """write_report 创建目录并写出 JSON、Markdown 与原始输出。"""
    paper = _paper(tmp_path)
    result = _result([_issue("问题一", "major")])
    report_dir = write_report(
        tmp_path / "reports",
        paper,
        result,
        _run_meta(),
        "RAW LLM OUTPUT",
    )
    assert report_dir == tmp_path / "reports" / paper.paper_id
    assert (report_dir / "report.json").is_file()
    assert (report_dir / "report.md").is_file()
    assert (report_dir / "llm_raw.txt").read_text(encoding="utf-8") == (
        "RAW LLM OUTPUT"
    )


def test_report_json_fields_complete(tmp_path: Path) -> None:
    """report.json 顶层字段完整，documents 仅含文件名。"""
    paper = _paper(tmp_path)
    result = _result([_issue("问题一", "major")])
    report_dir = write_report(
        tmp_path / "reports",
        paper,
        result,
        _run_meta(),
        "",
    )
    raw_text = (report_dir / "report.json").read_text(encoding="utf-8")
    assert "问题一" in raw_text
    data = json.loads(raw_text)
    assert data["schema_version"] == SCHEMA_VERSION == "1.0"
    assert data["paper"] == {
        "id": "paper_12345678",
        "documents": [
            {"file": "main.pdf", "role": "main", "sha256": "a" * 64},
            {
                "file": "supporting.pdf",
                "role": "si",
                "sha256": "b" * 64,
            },
        ],
    }
    assert data["verdict"] == {
        "risk_level": "high",
        "summary": "总体风险较高",
    }
    assert len(data["issues"]) == 1
    issue = data["issues"][0]
    assert set(issue) == {
        "category",
        "severity",
        "title",
        "description",
        "evidence",
        "rationale",
        "suggestion",
    }
    assert issue["evidence"][0]["document"] == "main.pdf"
    assert data["run"] == _run_meta()
    assert (report_dir / "llm_raw.txt").read_text(encoding="utf-8") == ""


def test_report_json_issues_sorted_by_severity(tmp_path: Path) -> None:
    """report.json 中问题按 critical → major → minor 稳定排序。"""
    paper = _paper(tmp_path)
    result = _result(
        [
            _issue("轻微问题", "minor"),
            _issue("严重问题", "critical"),
            _issue("中等问题", "major"),
        ]
    )
    report_dir = write_report(
        tmp_path / "reports",
        paper,
        result,
        _run_meta(),
        "",
    )
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    severities = [item["severity"] for item in data["issues"]]
    assert severities == ["critical", "major", "minor"]
    assert [item["title"] for item in data["issues"]] == [
        "严重问题",
        "中等问题",
        "轻微问题",
    ]


def test_render_markdown_no_issues(tmp_path: Path) -> None:
    """无问题时渲染“未发现问题。”并含标题与运行信息。"""
    paper = _paper(tmp_path)
    report_dir = write_report(
        tmp_path / "reports",
        paper,
        _result([]),
        _run_meta(),
        "",
    )
    markdown = (report_dir / "report.md").read_text(encoding="utf-8")
    assert "paper_12345678" in markdown
    assert "未发现问题。" in markdown
    assert "运行信息" in markdown
    assert "high" in markdown
    assert "总体风险较高" in markdown


def test_render_markdown_lists_issues_in_order(tmp_path: Path) -> None:
    """Markdown 按严重度排序并列出全部问题字段与证据。"""
    paper = _paper(tmp_path)
    result = _result(
        [
            _issue("轻微问题", "minor"),
            _issue(
                "严重问题",
                "critical",
                quote="关键逐字引文",
                location="p.9 Table 2",
            ),
            _issue("中等问题", "major"),
        ]
    )
    report_dir = write_report(
        tmp_path / "reports",
        paper,
        result,
        _run_meta(),
        "",
    )
    markdown = (report_dir / "report.md").read_text(encoding="utf-8")
    positions = [
        markdown.index("严重问题"),
        markdown.index("中等问题"),
        markdown.index("轻微问题"),
    ]
    assert positions == sorted(positions)
    assert "data" in markdown
    assert "critical" in markdown
    assert "严重问题的描述" in markdown
    assert "main.pdf" in markdown
    assert "p.9 Table 2" in markdown
    assert "关键逐字引文" in markdown
    assert "严重问题的理由" in markdown
    assert "严重问题的建议" in markdown


def test_render_markdown_run_info(tmp_path: Path) -> None:
    """Markdown 运行信息包含模型、用量、耗时与抽取后端缓存命中。"""
    paper = _paper(tmp_path)
    report_dir = write_report(
        tmp_path / "reports",
        paper,
        _result([_issue("问题一", "major")]),
        _run_meta(),
        "",
    )
    markdown = (report_dir / "report.md").read_text(encoding="utf-8")
    assert "test-model" in markdown
    assert "high" in markdown
    assert _PROMPT_HASH in markdown
    assert "single" in markdown
    assert "prompt_tokens=120" in markdown
    assert "completion_tokens=45" in markdown
    assert "1.23 s" in markdown
    assert "main.pdf" in markdown
    assert "pypdfium2" in markdown
    assert "mineru-api" in markdown
    assert "缓存命中=否" in markdown
    assert "缓存命中=是" in markdown


def test_render_markdown_handles_minimal_mapping() -> None:
    """render_markdown 对缺字段映射安全降级。"""
    markdown = render_markdown({"paper": {"id": "p1"}})
    assert "p1" in markdown
    assert "未发现问题。" in markdown
    assert "运行信息" in markdown
