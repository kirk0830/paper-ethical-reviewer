"""审查报告的结构化写出与 Markdown 渲染。"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from paper_ethical_reviewer.discover import PaperSpec
from paper_ethical_reviewer.llm.schema import ReviewResult

SCHEMA_VERSION = "1.1"

_REPORT_JSON_NAME = "report.json"
_REPORT_MD_NAME = "report.md"
_LLM_RAW_NAME = "llm_raw.txt"

_SEVERITY_ORDER: dict[str, int] = {
    "critical": 0,
    "major": 1,
    "minor": 2,
}
_RISK_LABELS: dict[str, str] = {
    "high": "高",
    "medium": "中",
    "low": "低",
    "none": "无",
}


def _as_mapping(value: Any) -> Mapping[str, Any]:
    """把任意值安全地视为映射。

    Args:
        value: 待检查的值。

    Returns:
        原值（若为 Mapping），否则为空字典。
    """
    if isinstance(value, Mapping):
        return value
    return {}


def _text(value: Any) -> str:
    """把字段值转为去除首尾空白的文本。

    Args:
        value: 原始字段值。

    Returns:
        字符串形式；None 转为空字符串。
    """
    if value is None:
        return ""
    return str(value).strip()


def _severity_key(issue: Mapping[str, Any]) -> int:
    """返回问题严重度的排序键。

    Args:
        issue: 问题字典。

    Returns:
        严重度序号；未知严重度排在最后。
    """
    severity = _text(issue.get("severity")).lower()
    return _SEVERITY_ORDER.get(severity, len(_SEVERITY_ORDER))


def _sorted_issues(
    issues: list[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    """按 critical → major → minor 稳定排序问题列表。

    Args:
        issues: 问题字典列表。

    Returns:
        排序后的新列表，同严重度保持原有顺序。
    """
    return sorted(issues, key=_severity_key)


def _build_report(
    paper: PaperSpec,
    result: ReviewResult,
    run_meta: Mapping[str, Any],
) -> dict[str, Any]:
    """组装 report.json 的顶层结构。

    Args:
        paper: 论文规格。
        result: 结构化审查结果。
        run_meta: 运行元信息。

    Returns:
        可直接序列化为 report.json 的字典。
    """
    issues: list[Mapping[str, Any]] = [
        issue.model_dump() for issue in result.issues
    ]
    return {
        "schema_version": SCHEMA_VERSION,
        "paper": {
            "id": paper.paper_id,
            "documents": [
                {
                    "file": document.path.name,
                    "role": document.role,
                    "sha256": document.sha256,
                }
                for document in paper.documents
            ],
        },
        "verdict": result.verdict.model_dump(),
        "issues": _sorted_issues(issues),
        "limitations": list(result.limitations),
        "run": dict(run_meta),
    }


def write_report(
    out_root: Path,
    paper: PaperSpec,
    result: ReviewResult,
    run_meta: Mapping[str, Any],
    llm_raw: str,
) -> Path:
    """写出单篇论文的审查报告目录。

    Args:
        out_root: 报告根目录。
        paper: 论文规格。
        result: 结构化审查结果。
        run_meta: 运行元信息。
        llm_raw: 模型原始输出文本，可为空。

    Returns:
        实际写出的报告目录路径 ``out_root/<paper_id>/``。

    Raises:
        OSError: 目录或文件写入失败。
    """
    report_dir = Path(out_root) / paper.paper_id
    report_dir.mkdir(parents=True, exist_ok=True)
    report = _build_report(paper, result, run_meta)
    json_text = json.dumps(report, ensure_ascii=False, indent=2)
    (report_dir / _REPORT_JSON_NAME).write_text(
        json_text + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (report_dir / _REPORT_MD_NAME).write_text(
        render_markdown(report),
        encoding="utf-8",
        newline="\n",
    )
    (report_dir / _LLM_RAW_NAME).write_text(
        llm_raw,
        encoding="utf-8",
        newline="",
    )
    return report_dir


def _render_evidence(issue: Mapping[str, Any]) -> list[str]:
    """渲染单条问题的证据列表。

    Args:
        issue: 问题字典。

    Returns:
        Markdown 行列表（不含空行结尾）。
    """
    lines = ["- evidence："]
    raw = issue.get("evidence")
    evidence = (
        [item for item in raw if isinstance(item, Mapping)]
        if isinstance(raw, list)
        else []
    )
    if not evidence:
        lines.append("  - （无）")
        return lines
    for item in evidence:
        document = _text(item.get("document")) or "（未知）"
        location = _text(item.get("location")) or "（未知）"
        quote = _text(item.get("quote"))
        lines.append(
            f"  - document：{document}；location：{location}；quote：{quote}"
        )
    return lines


def _render_issue(index: int, issue: Mapping[str, Any]) -> list[str]:
    """渲染单条问题的 Markdown 段落。

    Args:
        index: 问题序号（从 1 开始）。
        issue: 问题字典。

    Returns:
        Markdown 行列表。
    """
    severity = _text(issue.get("severity"))
    evidence_grade = _text(issue.get("evidence_grade"))
    category = _text(issue.get("category"))
    title = _text(issue.get("title"))
    description = _text(issue.get("description"))
    rationale = _text(issue.get("rationale")) or "（无）"
    suggestion = _text(issue.get("suggestion")) or "（无）"
    lines = [
        f"### {index}. [{severity}] {title}",
        "",
        f"- category：{category}",
        f"- severity：{severity}",
        f"- evidence_grade：{evidence_grade}",
        f"- title：{title}",
        f"- description：{description}",
    ]
    lines.extend(_render_evidence(issue))
    lines.append(f"- rationale：{rationale}")
    lines.append(f"- suggestion：{suggestion}")
    lines.append("")
    return lines


def _format_duration(value: Any) -> str:
    """格式化耗时字段。

    Args:
        value: 耗时秒数。

    Returns:
        带单位的文本。
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return _text(value) or "（未知）"
    return f"{value:.2f} s"


def _bool_label(value: Any) -> str:
    """把布尔标记转为中文是/否文本。

    Args:
        value: 原始布尔值或其它值。

    Returns:
        ``"是"`` 或 ``"否"``。
    """
    return "是" if value else "否"


def _render_run_info(run: Mapping[str, Any]) -> list[str]:
    """渲染运行信息段落。

    Args:
        run: report.json 中的 run 字段映射。

    Returns:
        Markdown 行列表。
    """
    usage = _as_mapping(run.get("usage"))
    model = _text(run.get("model")) or "（未知）"
    effort = _text(run.get("reasoning_effort")) or "（未设置）"
    prompt_hash = _text(run.get("prompt_sha256")) or "（未知）"
    mode = _text(run.get("mode")) or "（未知）"
    lines = [
        f"- 模型（model）：{model}",
        f"- reasoning_effort：{effort}",
        f"- 提示词哈希（prompt_sha256）：{prompt_hash}",
        f"- 模式（mode）：{mode}",
        (
            "- token 用量："
            f"prompt_tokens={usage.get('prompt_tokens', 0)}，"
            f"completion_tokens={usage.get('completion_tokens', 0)}"
        ),
        f"- 耗时（duration_s）：{_format_duration(run.get('duration_s'))}",
        "- PDF 抽取：",
    ]
    raw = run.get("extraction")
    items = (
        [item for item in raw if isinstance(item, Mapping)]
        if isinstance(raw, list)
        else []
    )
    if not items:
        lines.append("  - （无）")
    for item in items:
        filename = _text(item.get("file")) or "（未知）"
        backend = _text(item.get("backend")) or "（未知）"
        cache_hit = _bool_label(item.get("cache_hit"))
        pages = item.get("pages")
        quality_ok = _bool_label(item.get("quality_ok"))
        lines.append(
            f"  - {filename}：后端（backend）={backend}，"
            f"缓存命中={cache_hit}，页数={pages}，"
            f"质量合格={quality_ok}"
        )
    if run.get("partial"):
        lines.append("- 部分审查（partial）：是（存在未覆盖页）")
    map_reduce = _as_mapping(run.get("map_reduce"))
    if map_reduce:
        lines.append("- 分批审查统计（map_reduce）：")
        lines.append(
            f"  - 计划批次={map_reduce.get('planned_batches', 0)}，"
            f"完成批次={map_reduce.get('completed_batches', 0)}，"
            f"缓存命中={map_reduce.get('cache_hits', 0)}，"
            f"缓存 token={map_reduce.get('cached_tokens', 0)}，"
            f"抢救批次={map_reduce.get('salvaged_batches', 0)}"
        )
        raw_failed = map_reduce.get("failed_batches")
        failures = (
            [item for item in raw_failed if isinstance(item, Mapping)]
            if isinstance(raw_failed, list)
            else []
        )
        if failures:
            lines.append("  - 失败批次：")
            for item in failures:
                document = _text(item.get("document")) or "（未知）"
                raw_pages = item.get("pages")
                pages = (
                    "、".join(str(page) for page in raw_pages)
                    if isinstance(raw_pages, list) and raw_pages
                    else "未知"
                )
                reason = _text(item.get("reason")) or "（未知）"
                lines.append(
                    f"    - 第 {item.get('index', '?')} 批（{document}，"
                    f"页 {pages}）：{reason}"
                )
    return lines


def render_markdown(report: Mapping[str, Any]) -> str:
    """把报告字典渲染为 Markdown 文本。

    Args:
        report: 与 report.json 同构的字典。

    Returns:
        Markdown 字符串（以换行结尾）。
    """
    paper = _as_mapping(report.get("paper"))
    paper_id = _text(paper.get("id")) or "unknown"
    verdict = _as_mapping(report.get("verdict"))
    risk = _text(verdict.get("risk_level"))
    risk_label = _RISK_LABELS.get(risk, risk or "未知")
    summary = _text(verdict.get("summary")) or "（无）"
    raw_issues = report.get("issues")
    issues = (
        [item for item in raw_issues if isinstance(item, Mapping)]
        if isinstance(raw_issues, list)
        else []
    )
    ordered = _sorted_issues(issues)
    lines: list[str] = [f"# 伦理审查报告：{paper_id}", ""]
    run_mapping = _as_mapping(report.get("run"))
    if run_mapping.get("partial"):
        lines.extend(
            [
                "> ⚠️ 部分审查报告：本次审查有部分批次失败，部分页未纳入"
                "覆盖，结果存在遗漏风险。失败详情见下方“审查局限”与运行"
                "元信息。",
                "",
            ]
        )
    lines.extend(["## 结论", ""])
    lines.append(f"- 风险等级（risk_level）：{risk or '未知'}（{risk_label}）")
    lines.append(f"- 总结：{summary}")
    lines.extend(["", "## 问题", ""])
    if not ordered:
        lines.extend(["未发现问题。", ""])
    else:
        for index, issue in enumerate(ordered, start=1):
            lines.extend(_render_issue(index, issue))
    lines.extend(["## 审查局限与未完成检查", ""])
    raw_limits = report.get("limitations")
    limits = (
        [_text(item) for item in raw_limits]
        if isinstance(raw_limits, list)
        else []
    )
    limits = [item for item in limits if item]
    if not limits:
        lines.extend(["无。", ""])
    else:
        for item in limits:
            lines.append(f"- {item}")
        lines.append("")
    lines.extend(["## 运行信息", ""])
    lines.extend(_render_run_info(run_mapping))
    return "\n".join(lines).rstrip("\n") + "\n"
