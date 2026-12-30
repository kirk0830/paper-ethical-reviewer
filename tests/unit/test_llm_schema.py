"""LLM 结构化输出 schema 单元测试。"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from paper_ethical_reviewer.llm.schema import (
    Evidence,
    Issue,
    ReviewResult,
    Verdict,
    review_response_format,
    review_result_json_schema,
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
                "evidence_grade": "B",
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
        "limitations": [],
    }


def test_valid_payload_parses() -> None:
    """合法字典可以解析并保留字段。"""
    result = ReviewResult.model_validate(_valid_payload())
    assert result.verdict.risk_level == "medium"
    assert len(result.issues) == 1
    issue = result.issues[0]
    assert issue.severity == "major"
    assert issue.evidence_grade == "B"
    assert issue.evidence[0].location == "p.5 Fig.3"
    assert result.limitations == []


def test_missing_issues_rejected() -> None:
    """缺少 issues 字段时校验失败。"""
    payload = _valid_payload()
    del payload["issues"]
    with pytest.raises(ValidationError):
        ReviewResult.model_validate(payload)


def test_missing_limitations_rejected() -> None:
    """缺少 limitations 字段时校验失败。"""
    payload = _valid_payload()
    del payload["limitations"]
    with pytest.raises(ValidationError):
        ReviewResult.model_validate(payload)


def test_explicit_empty_lists_accepted() -> None:
    """显式给出空的 issues 与 limitations 合法。"""
    result = ReviewResult.model_validate(
        {
            "verdict": {"risk_level": "none", "summary": "未发现问题。"},
            "issues": [],
            "limitations": [],
        }
    )
    assert result.issues == []
    assert result.limitations == []


def test_review_result_extra_field_rejected() -> None:
    """ReviewResult 顶层出现未知字段时校验失败。"""
    payload = _valid_payload()
    payload["extra_key"] = "多余字段"
    with pytest.raises(ValidationError):
        ReviewResult.model_validate(payload)


def test_verdict_extra_field_rejected() -> None:
    """Verdict 中出现未知字段（如嵌套 issues）时校验失败。"""
    payload = _valid_payload()
    payload["verdict"]["issues"] = payload["issues"]
    payload["verdict"]["limitations"] = []
    with pytest.raises(ValidationError):
        ReviewResult.model_validate(payload)


def test_issue_extra_field_rejected() -> None:
    """Issue 出现未知字段时校验失败。"""
    payload = _valid_payload()
    payload["issues"][0]["extra_key"] = "多余字段"
    with pytest.raises(ValidationError):
        ReviewResult.model_validate(payload)


def test_evidence_extra_field_rejected() -> None:
    """Evidence 出现未知字段时校验失败。"""
    payload = _valid_payload()
    payload["issues"][0]["evidence"][0]["extra_key"] = "多余字段"
    with pytest.raises(ValidationError):
        ReviewResult.model_validate(payload)


def test_models_direct_extra_field_rejected() -> None:
    """各模型独立校验同样拒绝未知字段。"""
    with pytest.raises(ValidationError):
        Verdict(risk_level="low", summary="结论", extra_key="x")
    with pytest.raises(ValidationError):
        Issue(
            category="data",
            severity="minor",
            evidence_grade="C",
            title="标题",
            description="描述",
            extra_key="x",
        )
    with pytest.raises(ValidationError):
        Evidence(
            document="main.pdf",
            location="p.1",
            quote="引文",
            extra_key="x",
        )


def test_limitations_parsed() -> None:
    """Limitations 可解析字符串列表并原样保留。"""
    payload = _valid_payload()
    payload["limitations"] = ["无法运行代码复算", "无 Excel 源数据"]
    result = ReviewResult.model_validate(payload)
    assert result.limitations == ["无法运行代码复算", "无 Excel 源数据"]


@pytest.mark.parametrize("grade", ["A", "B", "C", "D"])
def test_evidence_grade_valid(grade: str) -> None:
    """evidence_grade 接受 A/B/C/D。"""
    payload = _valid_payload()
    payload["issues"][0]["evidence_grade"] = grade
    result = ReviewResult.model_validate(payload)
    assert result.issues[0].evidence_grade == grade


def test_evidence_grade_missing_rejected() -> None:
    """缺少 evidence_grade 时被拒绝。"""
    payload = _valid_payload()
    del payload["issues"][0]["evidence_grade"]
    with pytest.raises(ValidationError):
        ReviewResult.model_validate(payload)


@pytest.mark.parametrize("grade", ["E", "a", "", "AB", None])
def test_evidence_grade_invalid_rejected(grade: object) -> None:
    """非法 evidence_grade 被拒绝。"""
    payload = _valid_payload()
    payload["issues"][0]["evidence_grade"] = grade
    with pytest.raises(ValidationError):
        ReviewResult.model_validate(payload)


def test_issue_optional_fields_default() -> None:
    """Issue 的 evidence/rationale/suggestion 有默认值。"""
    issue = Issue.model_validate(
        {
            "category": "引用",
            "severity": "minor",
            "evidence_grade": "C",
            "title": "引用格式",
            "description": "引用格式不规范。",
        }
    )
    assert issue.evidence == []
    assert issue.rationale == ""
    assert issue.suggestion == ""
    assert issue.evidence_grade == "C"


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


def _assert_strict_objects(schema: dict[str, Any]) -> None:
    """递归断言所有 object schema 为严格模式且 required 覆盖全部字段。

    Args:
        schema: JSON Schema 节点。
    """
    if schema.get("type") == "object":
        assert schema.get("additionalProperties") is False
        assert set(schema.get("required", [])) == set(schema["properties"])
        for child in schema["properties"].values():
            _assert_strict_objects(child)
    elif schema.get("type") == "array":
        _assert_strict_objects(schema["items"])


def test_review_result_json_schema_matches_model_fields() -> None:
    """JSON Schema 顶层与嵌套字段与 pydantic 模型一致且全部严格。"""
    schema = review_result_json_schema()
    assert schema["required"] == ["verdict", "issues", "limitations"]
    assert set(schema["properties"]) == set(ReviewResult.model_fields)
    verdict_schema = schema["properties"]["verdict"]
    assert set(verdict_schema["properties"]) == set(Verdict.model_fields)
    issue_schema = schema["properties"]["issues"]["items"]
    assert set(issue_schema["properties"]) == set(Issue.model_fields)
    evidence_schema = issue_schema["properties"]["evidence"]["items"]
    assert set(evidence_schema["properties"]) == set(Evidence.model_fields)
    assert verdict_schema["properties"]["risk_level"]["enum"] == [
        "high",
        "medium",
        "low",
        "none",
    ]
    assert issue_schema["properties"]["severity"]["enum"] == [
        "critical",
        "major",
        "minor",
    ]
    assert issue_schema["properties"]["evidence_grade"]["enum"] == [
        "A",
        "B",
        "C",
        "D",
    ]
    _assert_strict_objects(schema)


def test_review_response_format_is_strict_json_schema() -> None:
    """首选 response_format 为携带严格 schema 的 json_schema。"""
    response_format = review_response_format()
    assert response_format["type"] == "json_schema"
    json_schema = response_format["json_schema"]
    assert json_schema["name"] == "paper_ethical_review_result"
    assert json_schema["strict"] is True
    assert json_schema["schema"] == review_result_json_schema()
