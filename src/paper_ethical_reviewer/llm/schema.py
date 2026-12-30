"""LLM 审查结构化输出的 pydantic 模型。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

RiskLevel = Literal["high", "medium", "low", "none"]
Severity = Literal["critical", "major", "minor"]
EvidenceGrade = Literal["A", "B", "C", "D"]


def _reject_blank(value: str) -> str:
    """校验字符串去空白后非空。

    Args:
        value: 待校验的字符串。

    Returns:
        原样返回的字符串。

    Raises:
        ValueError: 字符串去空白后为空。
    """
    if not value.strip():
        raise ValueError("字段不得为空或纯空白")
    return value


class Evidence(BaseModel):
    """单条证据：文档、位置与逐字引文。"""

    model_config = ConfigDict(extra="forbid")

    document: str
    location: str
    quote: str

    _check_document = field_validator("document")(_reject_blank)
    _check_location = field_validator("location")(_reject_blank)
    _check_quote = field_validator("quote")(_reject_blank)


class Issue(BaseModel):
    """单条审查问题。"""

    model_config = ConfigDict(extra="forbid")

    category: str
    severity: Severity
    evidence_grade: EvidenceGrade
    title: str
    description: str
    evidence: list[Evidence] = Field(default_factory=list)
    rationale: str = ""
    suggestion: str = ""

    _check_category = field_validator("category")(_reject_blank)
    _check_title = field_validator("title")(_reject_blank)
    _check_description = field_validator("description")(_reject_blank)


class Verdict(BaseModel):
    """总体审查结论。"""

    model_config = ConfigDict(extra="forbid")

    risk_level: RiskLevel
    summary: str

    _check_summary = field_validator("summary")(_reject_blank)


class ReviewResult(BaseModel):
    """一次审查（或分段审查的部分结果）的完整结构化输出。"""

    model_config = ConfigDict(extra="forbid")

    verdict: Verdict
    issues: list[Issue]
    limitations: list[str]


def review_result_json_schema() -> dict[str, Any]:
    """返回 schema 1.1 的 JSON Schema 表达（与 pydantic 模型等价）。

    所有对象均声明 ``additionalProperties: false`` 且列出全部必需字段
    （含带默认值的字段），以兼容 structured outputs 的严格模式。

    Returns:
        可直接用于 ``response_format.type=json_schema`` 的 schema 字典。
    """
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["verdict", "issues", "limitations"],
        "properties": {
            "verdict": {
                "type": "object",
                "additionalProperties": False,
                "required": ["risk_level", "summary"],
                "properties": {
                    "risk_level": {
                        "type": "string",
                        "enum": ["high", "medium", "low", "none"],
                    },
                    "summary": {"type": "string"},
                },
            },
            "issues": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "category",
                        "severity",
                        "evidence_grade",
                        "title",
                        "description",
                        "evidence",
                        "rationale",
                        "suggestion",
                    ],
                    "properties": {
                        "category": {"type": "string"},
                        "severity": {
                            "type": "string",
                            "enum": ["critical", "major", "minor"],
                        },
                        "evidence_grade": {
                            "type": "string",
                            "enum": ["A", "B", "C", "D"],
                        },
                        "title": {"type": "string"},
                        "description": {"type": "string"},
                        "evidence": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": [
                                    "document",
                                    "location",
                                    "quote",
                                ],
                                "properties": {
                                    "document": {"type": "string"},
                                    "location": {"type": "string"},
                                    "quote": {"type": "string"},
                                },
                            },
                        },
                        "rationale": {"type": "string"},
                        "suggestion": {"type": "string"},
                    },
                },
            },
            "limitations": {"type": "array", "items": {"type": "string"}},
        },
    }


def review_response_format() -> dict[str, Any]:
    """返回首选 ``response_format``（json_schema 严格模式）。

    Returns:
        OpenAI 兼容 ``response_format`` 字典。
    """
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "paper_ethical_review_result",
            "strict": True,
            "schema": review_result_json_schema(),
        },
    }
