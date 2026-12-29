"""LLM 结构化输出 schema 单元测试。"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from paper_ethical_reviewer.llm.schema import (
    Evidence,
    Issue,
    ReviewResult,
)


def _valid_payload() -> dict[str, Any]:
    """构造一个合法的审查结果字典。

    Returns:
        可直接传给 ReviewResult.model_validate 的字典。
    """
    return {
        "verdict": {"risk_level": "medium", "summary": "存在数据问题。"},
        "issues": [
            {
                "category": "数据与图像真实性",
                "severity": "major",
                "title": "图表疑似重复",
                "description": "Fig.1 与 Fig.3 疑似重复使用。",
                "evidence": [
                    {
                        "document": "main.pdf",
                        "location": "p.5 Fig.3",
                        "quote": "逐字原文片段",
                    }
                ],
                "rationale": "两图细节一致。",
                "suggestion": "提供原始数据。",
            }
        ],
    }


def test_valid_payload_parses() -> None:
    """合法字典可以解析并保留字段。"""
    result = ReviewResult.model_validate(_valid_payload())
    assert result.verdict.risk_level == "medium"
    assert len(result.issues) == 1
    issue = result.issues[0]
    assert issue.severity == "major"
    assert issue.evidence[0].location == "p.5 Fig.3"


def test_issues_default_empty() -> None:
    """缺少 issues 字段时默认为空列表。"""
    result = ReviewResult.model_validate(
        {"verdict": {"risk_level": "none", "summary": "未发现问题。"}}
    )
    assert result.issues == []


def test_issue_optional_fields_default() -> None:
    """Issue 的 evidence/rationale/suggestion 有默认值。"""
    issue = Issue.model_validate(
        {
            "category": "引用",
            "severity": "minor",
            "title": "引用格式",
            "description": "引用格式不规范。",
        }
    )
    assert issue.evidence == []
    assert issue.rationale == ""
    assert issue.suggestion == ""


@pytest.mark.parametrize("risk", ["severe", "HIGH", ""])
def test_invalid_risk_level_rejected(risk: str) -> None:
    """非法 risk_level 抛出 ValidationError。"""
    payload = _valid_payload()
    payload["verdict"]["risk_level"] = risk
    with pytest.raises(ValidationError):
        ReviewResult.model_validate(payload)


@pytest.mark.parametrize("severity", ["blocker", "MAJOR", ""])
def test_invalid_severity_rejected(severity: str) -> None:
    """非法 severity 抛出 ValidationError。"""
    payload = _valid_payload()
    payload["issues"][0]["severity"] = severity
    with pytest.raises(ValidationError):
        ReviewResult.model_validate(payload)


@pytest.mark.parametrize(
    "field",
    ["category", "title", "description"],
)
@pytest.mark.parametrize("blank", ["", "   ", "\t\n"])
def test_issue_blank_fields_rejected(field: str, blank: str) -> None:
    """Issue 必填字段为空或纯空白时被拒绝。"""
    payload = _valid_payload()
    payload["issues"][0][field] = blank
    with pytest.raises(ValidationError):
        ReviewResult.model_validate(payload)


@pytest.mark.parametrize("blank", ["", "  "])
def test_verdict_summary_blank_rejected(blank: str) -> None:
    """Verdict.summary 为空被拒绝。"""
    payload = _valid_payload()
    payload["verdict"]["summary"] = blank
    with pytest.raises(ValidationError):
        ReviewResult.model_validate(payload)


@pytest.mark.parametrize("field", ["document", "location", "quote"])
@pytest.mark.parametrize("blank", ["", "   "])
def test_evidence_blank_fields_rejected(field: str, blank: str) -> None:
    """Evidence 三个字段为空或纯空白时被拒绝。"""
    payload = _valid_payload()
    payload["issues"][0]["evidence"][0][field] = blank
    with pytest.raises(ValidationError):
        ReviewResult.model_validate(payload)


def test_evidence_direct_validation() -> None:
    """Evidence 独立校验拒绝空白 quote。"""
    with pytest.raises(ValidationError):
        Evidence(document="main.pdf", location="p.1", quote="  ")
