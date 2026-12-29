"""LLM 审查结构化输出的 pydantic 模型。"""

from __future__ import annotations

from typing import Literal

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
