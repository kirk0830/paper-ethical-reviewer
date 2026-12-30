"""单次 / map-reduce 审查编排与结构化输出解析。"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from partialjson import JSONParser
from pydantic import ValidationError

from paper_ethical_reviewer.llm.client import (
    LlmClient,
    LlmError,
    LlmLengthExhaustedError,
    LlmResponse,
    LlmUsage,
)
from paper_ethical_reviewer.llm.prompt import (
    SYSTEM_PROMPT,
    PaperDocument,
    _split_pages,
    build_messages,
    prompt_sha256,
)
from paper_ethical_reviewer.llm.schema import (
    Issue,
    ReviewResult,
    RiskLevel,
    Verdict,
)

_REPAIR_USER_TEMPLATE = (
    "上面的输出无法解析为合法 JSON（原因：{reason}）。"
    "请只输出符合要求的 JSON 对象。顶层必须包含 verdict、issues、"
    "limitations 三个字段；verdict 仅含 risk_level 与 summary，"
    "issues 与 limitations 不得嵌套在 verdict 内。"
    '结构示例：{{"verdict": {{"risk_level": "none", "summary": "..."}}, '
    '"issues": [], "limitations": [...]}}'
)
_CHAR_OVERLAP = 200
_BUDGET_MARGIN = 256
_MIN_CHUNK_BUDGET = 512
DEFAULT_MAX_IMAGES_PER_REQUEST = 8
MAX_IMAGES_HARD_LIMIT = 10
_IMAGE_TOKENS_BY_DPI: dict[int, int] = {100: 596, 150: 982, 200: 982}
_SUMMARY_LIMIT = 1000
_QUOTE_KEY_LIMIT = 80
_RISK_ORDER: dict[RiskLevel, int] = {
    "none": 0,
    "low": 1,
    "medium": 2,
    "high": 3,
}
CHECKPOINT_VERSION = 1
MAX_CHECKPOINT_BYTES = 200 * 1024 * 1024
CHECKPOINT_DIR_NAME = "review_batches"
_LENGTH_RETRY_MAX_TOKENS = 16000
_MIN_SPLIT_TOKENS = 2048
_MAX_SPLIT_DEPTH = 6
_TRUNCATED_LIMITATION = "输出曾因长度限制截断，经扩大预算后结构完整闭合"
_SALVAGE_SUMMARY = "模型输出未完整生成，以下为截断抢救保留的问题条目。"
_SALVAGE_SUMMARY_STRUCTURE = (
    "模型输出结构不符合约定 schema，以下为抢救保留的问题条目。"
)
_SALVAGE_NOTE_LENGTH = (
    "模型输出未完整闭合，已启用容错抢救：保留 {kept} 条完整问题、"
    "丢弃 {discarded} 条残缺/未写完条目，存在漏报风险。"
)
_SALVAGE_NOTE_STRUCTURE = (
    "模型输出结构不符合约定 schema，经嵌套上移与容错抢救保留条目："
    "保留 {kept} 条完整问题、丢弃 {discarded} 条不完整/不合法条目，"
    "存在漏报风险。"
)
SalvageCause = Literal["length", "structure"]
_ISSUE_WHITELIST = frozenset(
    {
        "category",
        "severity",
        "evidence_grade",
        "title",
        "description",
        "evidence",
        "rationale",
        "suggestion",
    }
)
_ISSUE_FRAGMENT_RE = re.compile(r'"issues"\s*:\s*\[\s*\{')
_VISION_IMAGE_HINTS = (
    "image",
    "vision",
    "multimodal",
    "图像",
    "视觉",
    "图片",
)
_VISION_UNSUPPORTED_HINTS = (
    "not support",
    "unsupported",
    "does not support",
    "不支持",
    "invalid image",
    "image_url",
    "image or video",
)
_CONTEXT_LIMIT_HINTS = (
    "context length",
    "context window",
    "maximum context",
    "context_length",
    "context_length_exceeded",
    "max context",
    "too many tokens",
    "input too long",
    "reduce the length",
    "token limit",
    "maximum context length",
    "上下文",
)

MERGE_SYSTEM_PROMPT = (
    "你是学术论文伦理审查助手。用户消息给出同一篇论文分段审查得到的多个"
    "部分结果（JSON 数组）。请合并为一个结果：\n"
    "1. 只合并去重，不得新增任何问题或证据，不得编造引文；唯一例外是"
    "跨批矛盾核对：不同批 findings 对同一数值、图注、单位或结论相互"
    "矛盾时，可合并或指出为一条问题，evidence 仅限各批已有证据或给定"
    "文本。\n"
    "2. 重复问题只保留一条，保留其中最严重的 severity（critical > major "
    "> minor），evidence_grade 取更强等级（A > B > C > D）。\n"
    "3. 不得丢弃任何有效问题；每条问题保留其 evidence_grade。\n"
    "4. 跨批矛盾核对：须对照用户消息中的全局上下文与各批结果，若不同"
    "批之间对同一对象存在相互矛盾的数值、单位、图注或结论，必须在合并"
    "结果中明确指出；不得因分批视野而忽略已有矛盾，也不得凭空编造。\n"
    "5. limitations 取各部分并集去重（保持出现顺序），不得丢弃；须结合"
    "用户消息开头的分批覆盖信息以全篇视角调和：若各批页集并集已覆盖"
    "全部页面，不得保留「仅部分页面」「未提供全文」「无法全文一致性"
    "核查」等单批局部视角表述；仅当并集未覆盖全页或跨批结果确有不一致"
    "时，才可写「跨部分一致性受限」；真实材料与能力边界须如实保留。\n"
    "6. 重新计算 verdict.risk_level（取各部分最高）与 verdict.summary"
    "（中文总体结论）。\n"
    "7. 只输出一个 JSON 对象，不得输出 JSON 以外的文字或代码块围栏，"
    "结构严格为：\n"
    '{"verdict": {"risk_level": "high|medium|low|none", '
    '"summary": "总体结论（中文）"}, '
    '"issues": [{"category": "", "severity": "critical|major|minor", '
    '"evidence_grade": "A|B|C|D", '
    '"title": "", "description": "", '
    '"evidence": [{"document": "", "location": "", "quote": ""}], '
    '"rationale": "", "suggestion": ""}], '
    '"limitations": ["..."]}'
)


class ReviewParseError(RuntimeError):
    """LLM 返回内容无法解析或校验为 ReviewResult。"""


class ReviewCancelled(RuntimeError):  # noqa: N818
    """引擎层在批次/子单元边界检测到取消请求。"""


class AllBatchesFailedError(ReviewParseError):
    """map-reduce 全部顶层批次均失败。"""

    def __init__(
        self,
        message: str,
        *,
        raw_outputs: tuple[str, ...] = (),
        usage: LlmUsage | None = None,
        failed_batches: tuple[dict[str, object], ...] = (),
        duration_s: float = 0.0,
        calls: int = 0,
    ) -> None:
        """初始化全批失败异常。

        Args:
            message: 错误描述。
            raw_outputs: 累计的模型原始返回。
            usage: 累计 token 用量。
            failed_batches: 失败批次摘要列表。
            duration_s: 运行秒数。
            calls: 累计 LLM 调用次数。
        """
        super().__init__(message)
        self.raw_outputs = raw_outputs
        self.usage = usage if usage is not None else LlmUsage()
        self.failed_batches = failed_batches
        self.duration_s = duration_s
        self.calls = calls


@dataclass(frozen=True)
class ReviewMeta:
    """一次审查运行的元信息。

    Attributes:
        mode: 实际执行模式，``"single"`` 或 ``"map-reduce"``。
        calls: 总 LLM 调用次数（含重试、二分与合并，不含缓存命中）。
        usage: 当次所有实际调用的 token 用量之和（不含缓存命中）。
        repair_retries: 解析失败或截断后的重试次数。
        raw_outputs: 每次调用返回的原始 content（含缓存恢复），按顺序。
        warnings: 运行告警。
        image_batches: 含图像请求的页归属。
        text_batches: 文本批次页归属。
        global_context_chars: 全局上下文字符数。
        partial: 是否存在未纳入合并的失败批次或丢失子批。
        planned_batches: 计划顶层批次数。
        completed_batches: 已获得可用结果的顶层批次数（含缓存命中）。
        cache_hits: 检查点命中批次数。
        cached_tokens: 缓存命中批恢复的 token 数（不计入 usage）。
        salvaged_batches: 发生 partialjson 抢救的批次数（子批丢失
            不计入，丢失页集记于 failed_batches）。
        salvage_causes: 每次抢救的原因（``length`` 长度截断 /
            ``structure`` 结构不符 schema），与 salvaged_batches 对应。
        failed_batches: 失败批次摘要（index/document/pages/reason）。
    """

    mode: str
    calls: int
    usage: LlmUsage
    repair_retries: int
    raw_outputs: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    image_batches: tuple[tuple[str, tuple[int, ...]], ...] = ()
    text_batches: tuple[tuple[str, tuple[int, ...]], ...] = ()
    global_context_chars: int = 0
    partial: bool = False
    planned_batches: int = 0
    completed_batches: int = 0
    cache_hits: int = 0
    cached_tokens: int = 0
    salvaged_batches: int = 0
    salvage_causes: tuple[str, ...] = ()
    failed_batches: tuple[dict[str, object], ...] = ()

    @property
    def image_count(self) -> int:
        """返回送入审查请求的图像总张数。

        Returns:
            各批次图像页数之和。
        """
        return sum(len(pages) for _, pages in self.image_batches)


def estimate_image_tokens(dpi: int) -> int:
    """按实测矩阵估算单页图像 token 数。

    Args:
        dpi: 渲染 DPI。

    Returns:
        单页图像 token 估算值（未知 DPI 时取 150 档上限）。
    """
    return _IMAGE_TOKENS_BY_DPI.get(int(dpi), 982)


def estimate_tokens(text: str) -> int:
    """启发式估算文本 token 数。

    ASCII 字符按 0.25 token、非 ASCII 字符按 1 token 计，总和向上取整。

    Args:
        text: 待估算文本。

    Returns:
        非负整数 token 估算值。
    """
    if not text:
        return 0
    ascii_chars = sum(1 for char in text if ord(char) < 128)
    non_ascii_chars = len(text) - ascii_chars
    return math.ceil(ascii_chars * 0.25 + non_ascii_chars)


def _strip_fence(text: str) -> str:
    """剥掉整体包裹的 Markdown 代码块围栏。

    Args:
        text: 已去除首尾空白的文本。

    Returns:
        去除围栏后的文本。
    """
    if not (text.startswith("```") and text.endswith("```")) or len(text) < 6:
        return text
    body = text[3:-3]
    if body.lstrip().startswith("json"):
        body = body.lstrip()[4:]
    return body.strip()


def _normalize_nested_batch_result(content: str) -> str | None:
    """将批次输出中嵌套在 verdict 内的 issues/limitations 无损上移。

    支持顶层只含 verdict，或顶层为 ``verdict``/``issues``/``limitations``
    子集且缺失字段可从 verdict 内补齐的批次常见结构；存在歧义或多余字段
    时返回 None，不强行转换。

    Args:
        content: 模型返回的原始 content。

    Returns:
        规范化后的 JSON 字符串；不适用时为 None。
    """
    text = content.strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    allowed_top = {"verdict", "issues", "limitations"}
    if not set(data) <= allowed_top or "verdict" not in data:
        return None
    verdict = data.get("verdict")
    if not isinstance(verdict, dict):
        return None
    nested_keys = {"issues", "limitations"}
    verdict_copy = dict(verdict)
    issues = data.get("issues")
    limitations = data.get("limitations")
    for key in nested_keys:
        if key in verdict_copy:
            if key in data:
                return None
            value = verdict_copy.pop(key)
        else:
            value = None
        if key == "issues" and value is not None:
            issues = value
        elif key == "limitations" and value is not None:
            limitations = value
    if set(verdict_copy) != {"risk_level", "summary"}:
        return None
    if issues is None or limitations is None:
        return None
    normalized = {
        "verdict": verdict_copy,
        "issues": issues,
        "limitations": limitations,
    }
    return json.dumps(normalized, ensure_ascii=False)


def parse_review_json(content: str) -> ReviewResult:
    """解析并校验 LLM 返回的审查 JSON。

    Args:
        content: 模型返回的原始 content。

    Returns:
        校验通过的 ReviewResult。

    Raises:
        ReviewParseError: 不是合法 JSON 对象或未通过 schema 校验。
    """
    text = content.strip()
    if not text:
        raise ReviewParseError("内容为空")
    text = _strip_fence(text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as first_error:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            raise ReviewParseError(f"不是合法 JSON：{first_error}") from (
                first_error
            )
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise ReviewParseError(f"不是合法 JSON：{exc}") from exc
    try:
        return ReviewResult.model_validate(data)
    except ValidationError as exc:
        raise ReviewParseError(f"schema 校验失败：{exc}") from exc


def _try_clean_parse(
    content: str,
    *,
    allow_nested: bool = False,
) -> ReviewResult | None:
    """尝试严格解析，可选地对批次嵌套结构做无损上移后再解析。

    Args:
        content: 模型返回的原始 content。
        allow_nested: 是否允许嵌套上移规范化。

    Returns:
        解析成功的 ReviewResult；失败时为 None。
    """
    try:
        return parse_review_json(content)
    except ReviewParseError:
        pass
    if not allow_nested:
        return None
    normalized = _normalize_nested_batch_result(content)
    if normalized is None:
        return None
    try:
        return parse_review_json(normalized)
    except ReviewParseError:
        return None


def is_vision_rejection(error: Exception) -> bool:
    """判断 LLM 错误是否属于可回退的端点拒图。

    HTTP 413 直接视为拒图；HTTP 400 需含图像关键词且不含上下文超长词与
    ``response_format``；415/422 维持图像+不支持双条件且排除上下文超长词。

    Args:
        error: LLM 调用抛出的异常。

    Returns:
        属于可回退的拒图错误时返回 True。
    """
    status = getattr(error, "status_code", None)
    message = str(error).lower()
    has_image = any(hint in message for hint in _VISION_IMAGE_HINTS)
    has_context = any(hint in message for hint in _CONTEXT_LIMIT_HINTS)
    has_unsupported = any(hint in message for hint in _VISION_UNSUPPORTED_HINTS)
    if status == 413:
        return True
    if status == 400:
        return (
            has_image and not has_context and "response_format" not in message
        )
    if status in (415, 422):
        return has_image and has_unsupported and not has_context
    if status is not None:
        return False
    return has_image and has_unsupported and not has_context


def is_context_limit_error(error: Exception) -> bool:
    """判断 LLM 错误是否属于输入上下文/token 超限。

    Args:
        error: LLM 调用抛出的异常。

    Returns:
        4xx（或无状态码）且消息含上下文超长特征时返回 True。
    """
    status = getattr(error, "status_code", None)
    if status is not None and not 400 <= status < 500:
        return False
    message = str(error).lower()
    return any(hint in message for hint in _CONTEXT_LIMIT_HINTS)


def _looks_like_issue_fragment(content: str) -> bool:
    """粗判原文是否含非空问题对象残片。

    Args:
        content: 模型返回的原始 content。

    Returns:
        含 ``"issues":[{"`` 形态时为 True。
    """
    return bool(_ISSUE_FRAGMENT_RE.search(content))


def _validate_issue_candidate(item: Any) -> Issue | None:
    """逐条校验抢救出的问题对象，必要时仅提取白名单键重试。

    Args:
        item: 部分解析得到的问题对象。

    Returns:
        合法 Issue；不合法时为 None。
    """
    if not isinstance(item, Mapping):
        return None
    try:
        return Issue.model_validate(dict(item))
    except ValidationError:
        pass
    extra_keys = set(item) - _ISSUE_WHITELIST
    if not extra_keys:
        return None
    trimmed = {key: item[key] for key in _ISSUE_WHITELIST if key in item}
    try:
        return Issue.model_validate(trimmed)
    except ValidationError:
        return None


def _extract_raw_issues(data: Mapping[str, Any]) -> tuple[list[Any], bool]:
    """从部分解析结果中定位原始 issues 列表，支持嵌套在 verdict 内。

    Args:
        data: partialjson 解析出的字典。

    Returns:
        元组 ``(原始 issues 列表, 是否存在 issues 字段)``。
    """
    issues = data.get("issues")
    if isinstance(issues, list):
        return issues, True
    verdict = data.get("verdict")
    if isinstance(verdict, Mapping):
        nested = verdict.get("issues")
        if isinstance(nested, list):
            return nested, True
    return [], False


def _salvage_risk(issues: Sequence[Issue]) -> RiskLevel:
    """按抢救出的问题最高严重度保守合成风险等级。

    Args:
        issues: 合法问题列表。

    Returns:
        合成后的风险等级。
    """
    severities = {issue.severity for issue in issues}
    if "critical" in severities:
        return "high"
    if "major" in severities:
        return "medium"
    if "minor" in severities:
        return "low"
    return "low"


def salvage_review_json(
    content: str,
    *,
    cause: SalvageCause = "length",
) -> tuple[ReviewResult, int] | None:
    """用 partialjson 解析失败输出并逐条抢救合法问题。

    Args:
        content: 模型返回的原始 content（截断或结构不符合 schema）。
        cause: 抢救原因，``length``（长度截断）或 ``structure``（结构
            不符合约定 schema）；决定合成结论与局限说明的措辞。

    Returns:
        元组 ``(抢救结果, 丢弃条数)``；完全无法抢救时为 None。
    """
    structure_cause = cause == "structure"
    text = content.strip()
    if not text:
        return None
    text = _strip_fence(text)
    start = text.find("{")
    if start < 0:
        return None
    try:
        data = JSONParser(strict=False).parse(text[start:])
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    raw_issues, _has_issues = _extract_raw_issues(data)
    valid_issues: list[Issue] = []
    for item in raw_issues:
        issue = _validate_issue_candidate(item)
        if issue is not None:
            valid_issues.append(issue)
    discarded = len(raw_issues) - len(valid_issues)
    if not valid_issues and discarded > 0:
        return None
    if not valid_issues and _looks_like_issue_fragment(content):
        return None
    verdict: Verdict | None = None
    verdict_raw = data.get("verdict")
    if isinstance(verdict_raw, Mapping):
        try:
            verdict = Verdict.model_validate(dict(verdict_raw))
        except ValidationError:
            verdict = None
    if verdict is None:
        verdict = Verdict(
            risk_level=_salvage_risk(valid_issues),
            summary=(
                _SALVAGE_SUMMARY_STRUCTURE
                if structure_cause
                else _SALVAGE_SUMMARY
            ),
        )
    limitations_raw = data.get("limitations")
    if not isinstance(limitations_raw, list) and isinstance(
        verdict_raw, Mapping
    ):
        nested = verdict_raw.get("limitations")
        if isinstance(nested, list):
            limitations_raw = nested
    limitations: list[str] = []
    seen: set[str] = set()
    if isinstance(limitations_raw, list):
        for item in limitations_raw:
            if not isinstance(item, str):
                continue
            cleaned = item.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                limitations.append(cleaned)
    template = (
        _SALVAGE_NOTE_STRUCTURE if structure_cause else _SALVAGE_NOTE_LENGTH
    )
    note = template.format(kept=len(valid_issues), discarded=discarded)
    if note not in seen:
        limitations.append(note)
    try:
        result = ReviewResult.model_validate(
            {
                "verdict": verdict.model_dump(),
                "issues": [issue.model_dump() for issue in valid_issues],
                "limitations": limitations,
            }
        )
    except ValidationError:
        return None
    return result, discarded


def _split_sections(markdown: str) -> list[str]:
    """按 Markdown 标题行与页码锚点边界切分文本。

    Args:
        markdown: 原始 Markdown 文本。

    Returns:
        非空白章节列表，拼接后与原文一致。
    """
    sections: list[str] = []
    buffer: list[str] = []
    for line in markdown.splitlines(keepends=True):
        stripped = line.lstrip()
        if stripped.startswith("#") or stripped.startswith("<!-- page:"):
            if buffer and "".join(buffer).strip():
                sections.append("".join(buffer))
            buffer = [line]
        else:
            buffer.append(line)
    if buffer and "".join(buffer).strip():
        sections.append("".join(buffer))
    return sections


def _char_split(text: str, budget: int) -> list[str]:
    """按字符切分超长文本，相邻块带固定字符重叠。

    Args:
        text: 待切分文本。
        budget: 单块 token 预算。

    Returns:
        切分后的文本块列表。
    """
    chunks: list[str] = []
    length = len(text)
    start = 0
    while start < length:
        tokens = 0.0
        end = start
        while end < length:
            weight = 0.25 if ord(text[end]) < 128 else 1.0
            if end > start and math.ceil(tokens + weight) > budget:
                break
            tokens += weight
            end += 1
        chunks.append(text[start:end])
        if end >= length:
            break
        start = max(start + 1, end - _CHAR_OVERLAP)
    return chunks


def _split_section_by_lines(section: str, budget: int) -> list[str]:
    """按行累积切分超长章节，超长单行再按字符切分。

    Args:
        section: 章节文本。
        budget: 单块 token 预算。

    Returns:
        切分后的文本块列表。
    """
    chunks: list[str] = []
    current = ""
    for line in section.splitlines(keepends=True):
        if estimate_tokens(line) > budget:
            if current:
                chunks.append(current)
                current = ""
            chunks.extend(_char_split(line, budget))
            continue
        candidate = current + line
        if current and estimate_tokens(candidate) > budget:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def _chunk_markdown(markdown: str, budget: int) -> list[str]:
    """将单份文档的 Markdown 切分为不超过预算的块。

    Args:
        markdown: 文档 Markdown。
        budget: 单块 token 预算。

    Returns:
        文本块列表。
    """
    if estimate_tokens(markdown) <= budget:
        return [markdown]
    pieces: list[str] = []
    for section in _split_sections(markdown):
        if estimate_tokens(section) <= budget:
            pieces.append(section)
        else:
            pieces.extend(_split_section_by_lines(section, budget))
    chunks: list[str] = []
    current = ""
    for piece in pieces:
        if not current:
            current = piece
        elif estimate_tokens(current + piece) <= budget:
            current += piece
        else:
            chunks.append(current)
            current = piece
    if current:
        chunks.append(current)
    return chunks


def _is_empty_issue_key(issue: Issue) -> str:
    """返回问题去重键中受首条证据引文影响的部分。

    Args:
        issue: 待计算的问题。

    Returns:
        截断并规范化的引文片段，无证据时为空字符串。
    """
    if not issue.evidence:
        return ""
    return issue.evidence[0].quote[:_QUOTE_KEY_LIMIT].strip().lower()


def deterministic_merge(partials: Sequence[ReviewResult]) -> ReviewResult:
    """确定性兜底合并：顺序并集、去重、取最高风险并拼接摘要。

    Args:
        partials: 各分块的部分审查结果。

    Returns:
        合并后的 ReviewResult。
    """
    issues: list[Issue] = []
    seen: set[tuple[str, str, str]] = set()
    for part in partials:
        for issue in part.issues:
            key = (
                issue.category.strip().lower(),
                issue.title.strip().lower(),
                _is_empty_issue_key(issue),
            )
            if key in seen:
                continue
            seen.add(key)
            issues.append(issue)
    risk_level: RiskLevel = "none"
    for part in partials:
        if _RISK_ORDER[part.verdict.risk_level] > _RISK_ORDER[risk_level]:
            risk_level = part.verdict.risk_level
    summaries = [
        part.verdict.summary.strip()
        for part in partials
        if part.verdict.summary.strip()
    ]
    summary = "；".join(summaries)[:_SUMMARY_LIMIT]
    if not summary:
        summary = "无可用的分块摘要"
    limitations: list[str] = []
    seen_limits: set[str] = set()
    for part in partials:
        for item in part.limitations:
            if item in seen_limits:
                continue
            seen_limits.add(item)
            limitations.append(item)
    return ReviewResult(
        verdict=Verdict(risk_level=risk_level, summary=summary),
        issues=issues,
        limitations=limitations,
    )


@dataclass
class _UnitOutcome:
    """单个批次/子单元的恢复链结果。"""

    result: ReviewResult | None = None
    clean: bool = False
    salvaged: bool = False
    lost_pages: tuple[tuple[int, ...], ...] = ()
    last_content: str | None = None
    reason: str | None = None
    last_cause: str | None = None
    salvage_cause: str | None = None


@dataclass
class _RunState:
    """一次审查运行期间的可变累计状态。"""

    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    repair_retries: int = 0
    raw_outputs: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    image_batches: list[tuple[str, tuple[int, ...]]] = field(
        default_factory=list
    )
    text_batches: list[tuple[str, tuple[int, ...]]] = field(
        default_factory=list
    )
    global_context_chars: int = 0
    planned_batches: int = 0
    completed_batches: int = 0
    cache_hits: int = 0
    cached_tokens: int = 0
    salvaged_batches: int = 0
    salvage_causes: list[str] = field(default_factory=list)
    failed_batches: list[dict[str, object]] = field(default_factory=list)
    merge_fallback: bool = False

    def record(self, response: LlmResponse) -> None:
        """记录一次成功的 LLM 调用。

        Args:
            response: 客户端返回的响应。
        """
        self.calls += 1
        self.prompt_tokens += response.usage.prompt_tokens
        self.completion_tokens += response.usage.completion_tokens
        self.raw_outputs.append(response.content)

    def restore_cached(
        self,
        usage: LlmUsage,
        raw_outputs: Sequence[str],
    ) -> None:
        """记录一次检查点命中（不计入当次 usage 与调用次数）。

        Args:
            usage: 缓存记录中的 token 用量。
            raw_outputs: 缓存记录中的模型原始返回。
        """
        self.cache_hits += 1
        self.cached_tokens += usage.prompt_tokens + usage.completion_tokens
        self.raw_outputs.extend(raw_outputs)

    def record_salvage(self, cause: str) -> None:
        """记录一次 partialjson 抢救及其原因。

        Args:
            cause: 抢救原因，``length`` 或 ``structure``。
        """
        self.salvaged_batches += 1
        self.salvage_causes.append(cause)

    def to_usage(self) -> LlmUsage:
        """返回累计 token 用量。

        Returns:
            LlmUsage 实例。
        """
        return LlmUsage(
            prompt_tokens=self.prompt_tokens,
            completion_tokens=self.completion_tokens,
        )

    def to_meta(
        self,
        mode: str,
        *,
        partial: bool = False,
        planned_batches: int = 0,
    ) -> ReviewMeta:
        """生成不可变的元信息。

        Args:
            mode: 实际执行模式。
            partial: 是否存在未覆盖页集/失败批次。
            planned_batches: 计划顶层批次数。

        Returns:
            ReviewMeta 实例。
        """
        return ReviewMeta(
            mode=mode,
            calls=self.calls,
            usage=self.to_usage(),
            repair_retries=self.repair_retries,
            raw_outputs=tuple(self.raw_outputs),
            warnings=tuple(self.warnings),
            image_batches=tuple(self.image_batches),
            text_batches=tuple(self.text_batches),
            global_context_chars=self.global_context_chars,
            partial=partial,
            planned_batches=planned_batches,
            completed_batches=self.completed_batches,
            cache_hits=self.cache_hits,
            cached_tokens=self.cached_tokens,
            salvaged_batches=self.salvaged_batches,
            salvage_causes=tuple(self.salvage_causes),
            failed_batches=tuple(self.failed_batches),
        )

    def record_image_batch(self, doc: PaperDocument) -> None:
        """记录一次含图像请求的文档与图像页归属。

        Args:
            doc: 送入该次请求的文档。
        """
        if not doc.images:
            return
        pages = tuple(sorted({image.page_no for image in doc.images}))
        self.image_batches.append((doc.filename, pages))


def _vision_chunks(
    documents: Sequence[PaperDocument],
    *,
    budget: int,
    max_images: int,
    image_tokens: int,
) -> list[PaperDocument]:
    """按页与图像数上限把文档切分为请求批次。

    含图像的文档按页码锚点拆页后贪心装批：单批图像数不超过
    ``max_images``，且文本估算 + 图像 token 不超过 ``budget``。无图像的
    文档沿用文本切块逻辑。

    Args:
        documents: 文档序列。
        budget: 单批 token 预算（文本 + 图像）。
        max_images: 单批图像数上限。
        image_tokens: 单页图像 token 估算值。

    Returns:
        批次文档列表，顺序与输入一致。
    """
    batches: list[PaperDocument] = []
    for doc in documents:
        if not doc.images:
            for piece in _chunk_markdown(doc.markdown, budget):
                batches.append(
                    PaperDocument(
                        role=doc.role,
                        filename=doc.filename,
                        markdown=piece,
                    )
                )
            continue
        images_by_page: dict[int, list] = {}
        for image in doc.images:
            images_by_page.setdefault(image.page_no, []).append(image)
        units: list[tuple[str, tuple]] = []
        for page_no, text in _split_pages(doc.markdown):
            page_images = tuple(
                images_by_page.get(page_no, []) if page_no is not None else ()
            )
            piece_budget = budget - len(page_images) * image_tokens
            if estimate_tokens(text) <= max(piece_budget, _MIN_CHUNK_BUDGET):
                units.append((text, page_images))
                continue
            sub_budget = max(
                piece_budget - _BUDGET_MARGIN,
                _MIN_CHUNK_BUDGET,
            )
            pieces = _chunk_markdown(text, sub_budget)
            for index, piece in enumerate(pieces):
                units.append((piece, page_images if index == 0 else ()))
        current_text = ""
        current_images: list = []
        current_tokens = 0

        def flush(
            doc_role: str = doc.role,
            doc_name: str = doc.filename,
        ) -> None:
            nonlocal current_text, current_images, current_tokens
            if not current_text:
                return
            batches.append(
                PaperDocument(
                    role=doc_role,
                    filename=doc_name,
                    markdown=current_text,
                    images=tuple(current_images),
                )
            )
            current_text = ""
            current_images = []
            current_tokens = 0

        for text, unit_images in units:
            unit_tokens = (
                estimate_tokens(text) + len(unit_images) * image_tokens
            )
            if current_text and (
                len(current_images) + len(unit_images) > max_images
                or current_tokens + unit_tokens > budget
            ):
                flush()
            if not current_text:
                current_text = text
                current_images = list(unit_images)
                current_tokens = unit_tokens
            else:
                current_text += text
                current_images.extend(unit_images)
                current_tokens += unit_tokens
        flush()
    return batches


@dataclass(frozen=True)
class BatchScope:
    """单个 map 批次的覆盖元数据。

    Attributes:
        index: 批次序号（从 1 开始）。
        total: 总批次数。
        filename: 本批所属文档文件名。
        pages: 本批覆盖的页码集合（可能为空表示未含页码锚点）。
        document_pages: 该文档的总页码集合（未知时为空元组）。
    """

    index: int
    total: int
    filename: str
    pages: tuple[int, ...]
    document_pages: tuple[int, ...]


def _page_anchors(markdown: str) -> tuple[int, ...]:
    """提取 Markdown 中的页码锚点集合。

    Args:
        markdown: 含 ``<!-- page: N -->`` 锚点的 Markdown。

    Returns:
        升序去重的页码元组。
    """
    pages = {page for page, _ in _split_pages(markdown) if page is not None}
    return tuple(sorted(pages))


def _document_page_map(
    documents: Sequence[PaperDocument],
) -> dict[str, tuple[int, ...]]:
    """计算每份原始文档的总页码集合（文本锚点 ∪ 图像页码）。

    Args:
        documents: 原始文档序列。

    Returns:
        文件名到升序页码元组的映射。
    """
    result: dict[str, set[int]] = {}
    for doc in documents:
        pages = result.setdefault(doc.filename, set())
        pages.update(_page_anchors(doc.markdown))
        pages.update(image.page_no for image in doc.images)
    return {name: tuple(sorted(pages)) for name, pages in result.items()}


def _chunk_pages(chunk: PaperDocument) -> tuple[int, ...]:
    """返回单个批次文档覆盖的页码集合。

    Args:
        chunk: 批次文档。

    Returns:
        升序去重的页码元组；未含锚点与图像时为空。
    """
    pages = set(_page_anchors(chunk.markdown))
    pages.update(image.page_no for image in chunk.images)
    return tuple(sorted(pages))


def _format_page_ranges(pages: Sequence[int]) -> str:
    """把页码集合格式化为连续区间文本（如 ``1–8、10``）。

    Args:
        pages: 页码序列。

    Returns:
        格式化后的页码文本；空序列返回空字符串。
    """
    unique = sorted(set(pages))
    if not unique:
        return ""
    ranges: list[str] = []
    start = previous = unique[0]
    for page in unique[1:]:
        if page == previous + 1:
            previous = page
            continue
        ranges.append(
            str(start) if start == previous else f"{start}–{previous}"
        )
        start = previous = page
    ranges.append(str(start) if start == previous else f"{start}–{previous}")
    return "、".join(ranges)


GLOBAL_CONTEXT_MAX_TOKENS = 1500
_TITLE_MAX_CHARS = 200
_ABSTRACT_MAX_CHARS = 700
_HEADINGS_MAX_CHARS = 700
_ANCHOR_LINE_RE = re.compile(r"^\s*<!--\s*page:\s*\d+\s*-->\s*$")
_HEADING_LINE_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
_ABSTRACT_HEADING_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\d+\.?\s*)?(?:abstract|摘要)\s*[:：]?\s*$",
    re.IGNORECASE,
)
_ABSTRACT_INLINE_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\d+\.?\s*)?(?:abstract|摘要)\s*[:：]\s*(.+)$",
    re.IGNORECASE,
)
_ROMAN_HEADING_RE = re.compile(
    r"(?:^|\s)((?:[IVXLC]+)\.\s+[A-Z][A-Z0-9 ,\-]{2,60})"
)
_BACK_SECTION_RE = re.compile(
    r"^(?:APPENDIX(?:\s+[A-Z0-9]+)?|ACKNOWLEDGMENTS?|REFERENCES|"
    r"SUPPLEMENTARY [A-Z ]{2,40})$"
)
_ABSTRACT_START_RE = re.compile(r"^(?:We|This|Here|In this|The present)\b")


def _clean_inline(text: str) -> str:
    """压缩空白为单空格并去除首尾空白。

    Args:
        text: 原始文本。

    Returns:
        规范化后的单行文本。
    """
    return " ".join(text.split())


def _truncate_chars(text: str, limit: int) -> str:
    """按字符数上限截断文本并追加省略号。

    Args:
        text: 原始文本。
        limit: 最大字符数。

    Returns:
        不超过上限的文本。
    """
    if len(text) <= limit:
        return text
    return text[: max(limit - 1, 0)].rstrip() + "…"


def _truncate_to_tokens(text: str, max_tokens: int) -> str:
    """按 token 估算上限截断文本并追加省略号。

    Args:
        text: 原始文本。
        max_tokens: 最大 token 估算值。

    Returns:
        估算 token 不超过上限的文本。
    """
    if estimate_tokens(text) <= max_tokens:
        return text
    budget = max(max_tokens - 1, 0)
    tokens = 0.0
    end = 0
    for char in text:
        weight = 0.25 if ord(char) < 128 else 1.0
        if math.ceil(tokens + weight) > budget:
            break
        tokens += weight
        end += 1
    return text[:end].rstrip() + "…"


def _extract_title(markdown: str) -> str:
    """提取 Markdown 首标题（无标题行时取首个非空行）。

    Args:
        markdown: 含页码锚点的 Markdown 文本。

    Returns:
        截断后的标题文本；找不到时为空字符串。
    """
    for line in markdown.splitlines():
        stripped = line.strip()
        if not stripped or _ANCHOR_LINE_RE.match(stripped):
            continue
        match = _HEADING_LINE_RE.match(line)
        text = match.group(1) if match else stripped
        return _truncate_chars(_clean_inline(text), _TITLE_MAX_CHARS)
    return ""


def _collect_paragraph(lines: Sequence[str], start: int) -> str:
    """从起始行收集连续段落文本，直到空行、标题或页码锚点。

    Args:
        lines: 文本行序列。
        start: 起始行下标。

    Returns:
        规范化后的段落文本。
    """
    collected: list[str] = []
    length = 0
    for line in lines[start:]:
        stripped = line.strip()
        if not stripped:
            if collected:
                break
            continue
        if (
            _ANCHOR_LINE_RE.match(stripped)
            or _HEADING_LINE_RE.match(line)
            or _ROMAN_HEADING_RE.search(stripped)
        ):
            break
        collected.append(stripped)
        length += len(stripped)
        if length >= _ABSTRACT_MAX_CHARS * 2:
            break
    return _clean_inline(" ".join(collected))


def _extract_abstract(markdown: str) -> str:
    """提取摘要段（Abstract/摘要标题下首段，或首页首段兜底）。

    Args:
        markdown: 含页码锚点的 Markdown 文本。

    Returns:
        截断后的摘要文本；找不到时为空字符串。
    """
    lines = markdown.splitlines()
    for index, line in enumerate(lines):
        inline = _ABSTRACT_INLINE_RE.match(line)
        if inline:
            return _truncate_chars(
                _clean_inline(inline.group(1)), _ABSTRACT_MAX_CHARS
            )
        if _ABSTRACT_HEADING_RE.match(line.strip()):
            paragraph = _collect_paragraph(lines, index + 1)
            if paragraph:
                return _truncate_chars(paragraph, _ABSTRACT_MAX_CHARS)
    page_one_lines: list[str] = []
    for line in lines:
        if _ANCHOR_LINE_RE.match(line.strip()):
            if page_one_lines:
                break
            continue
        page_one_lines.append(line)
    for index, line in enumerate(page_one_lines):
        stripped = line.strip()
        if len(stripped) >= 40 and _ABSTRACT_START_RE.match(stripped):
            paragraph = _collect_paragraph(page_one_lines, index)
            if paragraph:
                return _truncate_chars(paragraph, _ABSTRACT_MAX_CHARS)
    return ""


def _extract_headings(markdown: str) -> list[str]:
    """提取各级章节标题清单（Markdown 标题与常见文本标题回退）。

    Args:
        markdown: 含页码锚点的 Markdown 文本。

    Returns:
        去重保序的标题列表。
    """
    headings: list[str] = []
    seen: set[str] = set()

    def add(text: str) -> None:
        cleaned = _truncate_chars(_clean_inline(text), 120)
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            headings.append(cleaned)

    for line in markdown.splitlines():
        stripped = line.strip()
        if not stripped or _ANCHOR_LINE_RE.match(stripped):
            continue
        match = _HEADING_LINE_RE.match(line)
        if match:
            add(match.group(1))
            continue
        if _BACK_SECTION_RE.fullmatch(stripped):
            add(stripped)
            continue
        if len(stripped) > 120:
            continue
        for roman in _ROMAN_HEADING_RE.finditer(stripped):
            candidate = _clean_inline(roman.group(1))
            tokens = candidate.split()
            if len(tokens) >= 2 and any(
                len(token) >= 3 for token in tokens[1:]
            ):
                add(candidate)
    return headings


def _build_global_context(
    documents: Sequence[PaperDocument],
    document_pages: dict[str, tuple[int, ...]],
) -> str:
    """构造各批共享的全局上下文（标题/摘要/章节标题/总页数）。

    Args:
        documents: 原始文档序列。
        document_pages: 文件名到升序页码元组的映射。

    Returns:
        受 ``GLOBAL_CONTEXT_MAX_TOKENS`` 上限约束的全局上下文文本；
        输入为空时返回空字符串。
    """
    if not documents:
        return ""
    lines = ["## 全局上下文（全篇概览，各批共享，仅供定位与跨批参照）"]
    for doc in documents:
        pages = document_pages.get(doc.filename, ())
        page_desc = f"共 {len(pages)} 页" if pages else "总页数未知"
        lines.append(f"### {doc.filename}（{page_desc}）")
        title = _extract_title(doc.markdown)
        if title:
            lines.append(f"- 标题：{title}")
        abstract = _extract_abstract(doc.markdown)
        if abstract:
            lines.append(f"- 摘要（节选）：{abstract}")
        headings = _extract_headings(doc.markdown)
        if headings:
            joined = _truncate_chars("；".join(headings), _HEADINGS_MAX_CHARS)
            lines.append(f"- 章节标题：{joined}")
    return _truncate_to_tokens("\n".join(lines), GLOBAL_CONTEXT_MAX_TOKENS)


def _batch_context_text(scope: BatchScope) -> str:
    """构造 map 批次的上下文说明文本。

    Args:
        scope: 批次覆盖元数据。

    Returns:
        注入批提示的上下文文本。
    """
    if scope.pages:
        pages_desc = f"第 {_format_page_ranges(scope.pages)} 页"
    else:
        pages_desc = "文本分段（未含页码锚点）"
    if scope.document_pages:
        total_desc = f"（{scope.filename} 共 {len(scope.document_pages)} 页）"
    else:
        total_desc = f"（{scope.filename} 页数未知）"
    return "\n".join(
        [
            "## 批次上下文",
            f"本批审查 {scope.filename} {pages_desc}{total_desc}，"
            f"属第 {scope.index}/{scope.total} 批；其余页由其他批次覆盖，"
            "合并阶段将汇总全篇并统一给出全篇 limitations。",
            "本批 limitations 只写本批材料/能力边界（如无像素级算法取证"
            "工具、无 Excel/Source Data、无法运行代码等），不得声称"
            "「全文未提供」「仅提供部分页面」「跨页缺失」「无法全文一致性"
            "核查」等；跨页一致性核查由合并阶段以全篇视角表述。",
            "输出须严格遵循 system 消息的固定 JSON 结构：顶层包含 verdict、"
            "issues、limitations；verdict 仅含 risk_level 与 summary。",
        ]
    )


def _merge_context_text(
    scopes: Sequence[BatchScope],
    document_pages: dict[str, tuple[int, ...]],
    *,
    global_context: str = "",
) -> str:
    """构造 merge 提示中的全局上下文、分批覆盖与调和说明。

    Args:
        scopes: 各批次覆盖元数据。
        document_pages: 各原始文档的总页码集合。
        global_context: 各批共享的全局上下文文本；为空时不注入。

    Returns:
        合并提示前缀文本。
    """
    lines: list[str] = []
    if global_context:
        lines.extend([global_context, ""])
    lines.extend(
        [
            "## 分批覆盖信息（合并前必读）",
            f"本次审查共 {len(scopes)} 个批次：",
        ]
    )
    union: dict[str, set[int]] = {}
    for scope in scopes:
        union.setdefault(scope.filename, set()).update(scope.pages)
        if scope.pages:
            batch_pages = f"第 {_format_page_ranges(scope.pages)} 页"
        else:
            batch_pages = "页集未知"
        lines.append(
            f"- 第 {scope.index} 批（{scope.filename}）：{batch_pages}"
        )
    lines.append("按文档合并后的页集并集：")
    all_covered = bool(document_pages)
    any_known = False
    for filename, doc_pages in document_pages.items():
        union_pages = tuple(sorted(union.get(filename, set())))
        if not doc_pages:
            desc = (
                f"第 {_format_page_ranges(union_pages)} 页"
                if union_pages
                else "页集未知"
            )
            lines.append(f"- {filename}：{desc}（该文档总页数未知）")
            continue
        any_known = True
        covered = set(union_pages) >= set(doc_pages)
        if not covered:
            all_covered = False
        desc = (
            f"第 {_format_page_ranges(union_pages)} 页"
            if union_pages
            else "无页集信息"
        )
        status = "已覆盖全部页面" if covered else "未覆盖全部页面"
        lines.append(
            f"- {filename}：{desc}（该文档共 {len(doc_pages)} 页，{status}）"
        )
    if all_covered and any_known:
        coverage = "上述页集并集已覆盖全部文档的所有页面（全篇覆盖）。"
    else:
        coverage = "页集并集未确认覆盖全部页面。"
    lines.append(coverage)
    lines.extend(
        [
            "## 跨批矛盾核对",
            "1. 请对照上述全局上下文与各批 findings，核对跨批矛盾：若不同"
            "批次对同一数值、单位、图注、章节或结论的表述相互矛盾（如同"
            "一量给出不同数值、跨页单位不一致、批间结论互斥），必须在合并"
            "结果中明确指出，可合并为一条 issue 并保留各批已有 evidence；"
            "不得编造引文或证据。",
            "2. 若未发现跨批矛盾，不得凭空新增问题；单批内部已发现的问题"
            "照常保留，不得因合并而丢弃。",
            "## 调和要求",
            "1. 最终 limitations 须以全篇视角调和与去重：若某批 limitations "
            "声称「仅部分页面」「未提供全文」「无法全文一致性核查」等仅由"
            "分批造成的单批局部视角表述，且上述并集已覆盖全部页面，则不得"
            "原样保留，应删除或改写为全篇视角表述。",
            "2. 仅当并集未覆盖全部页面，或跨批审查结果确有不一致时，才可写"
            "「跨部分一致性受限」并说明具体范围。",
            "3. 真实材料与能力边界（如无像素级算法取证工具、无 Excel/"
            "Source Data、无法运行代码、无法联网等）必须如实保留。",
        ]
    )
    return "\n".join(lines)


def _sha256_text(text: str) -> str:
    """返回文本 UTF-8 编码的 sha256 十六进制摘要。

    Args:
        text: 输入文本。

    Returns:
        64 位十六进制摘要。
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _safe_usage_int(value: Any) -> int:
    """把缓存中的 token 字段安全转为非负整数。

    Args:
        value: 原始字段值。

    Returns:
        合法非负整数，其他情况返回 0。
    """
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return 0


def _redact_reason(reason: str | None) -> str:
    """把失败原因压缩为单行短文本（≤200 字）。

    Args:
        reason: 原始失败原因。

    Returns:
        单行截断后的原因。
    """
    text = " ".join(str(reason or "批次审查失败").split())
    return text[:200]


def _salvage_cause_or_default(cause: str | None) -> SalvageCause:
    """把可选原因规范为抢救原因取值。

    Args:
        cause: 记录到的原因（可能为 None）。

    Returns:
        ``structure``（仅当显式记录为结构原因时）或 ``length``。
    """
    return "structure" if cause == "structure" else "length"


class ReviewEngine:
    """按上下文预算自动选择单次或 map-reduce 的审查编排器。"""

    def __init__(
        self,
        client: LlmClient,
        *,
        context_window: int = 128000,
        output_reserve_tokens: int = 4000,
        max_images_per_request: int = DEFAULT_MAX_IMAGES_PER_REQUEST,
        vision_dpi: int = 150,
        max_tokens: int | None = None,
        checkpoint_dir: Path | None = None,
        no_cache: bool = False,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> None:
        """初始化审查引擎。

        Args:
            client: LLM 客户端。
            context_window: 模型上下文窗口 token 数。
            output_reserve_tokens: 为模型输出预留的 token 数。
            max_images_per_request: 单次请求图像数上限（1~10）。
            vision_dpi: 视觉渲染 DPI，用于图像 token 估算。
            max_tokens: 首次调用显式携带的输出上限；None 或 0 表示不传
                （服务端默认）。恢复链重发预算不受此值限制。
            checkpoint_dir: 批次检查点目录；None 时不读写检查点。
            no_cache: 为 True 时既不读也不写批次检查点。
            on_event: 可选事件回调 ``(event_name, fields)``。
            should_cancel: 可选取消检查回调，返回 True 时在边界中止。

        Raises:
            ValueError: 图像数上限不在 1~10 之间，或 max_tokens 为负。
        """
        if (
            isinstance(max_images_per_request, bool)
            or not 1 <= max_images_per_request <= MAX_IMAGES_HARD_LIMIT
        ):
            raise ValueError(
                f"max_images_per_request 仅允许 1~"
                f"{MAX_IMAGES_HARD_LIMIT}，收到: {max_images_per_request!r}"
            )
        if max_tokens is not None and (
            isinstance(max_tokens, bool) or max_tokens < 0
        ):
            raise ValueError(
                f"max_tokens 仅允许正整数或 None，收到: {max_tokens!r}"
            )
        self.client = client
        self.context_window = context_window
        self.output_reserve_tokens = output_reserve_tokens
        self.max_images_per_request = max_images_per_request
        self.vision_dpi = vision_dpi
        self.max_tokens = max_tokens if max_tokens else None
        self.checkpoint_dir = checkpoint_dir
        self.no_cache = no_cache
        self.on_event = on_event
        self.should_cancel = should_cancel

    def _emit(self, event: str, **fields: Any) -> None:
        """向注入的事件回调发送一条事件。

        Args:
            event: 事件名。
            **fields: 事件字段。
        """
        if self.on_event is not None:
            self.on_event(event, fields)

    def _check_cancel(self) -> None:
        """在取消回调返回 True 时抛出 ReviewCancelled。

        Raises:
            ReviewCancelled: 收到取消请求。
        """
        if self.should_cancel is not None and self.should_cancel():
            raise ReviewCancelled()

    def _fits_single(
        self,
        prompt: str,
        documents: Sequence[PaperDocument],
    ) -> bool:
        """判断全部输入加输出预留是否可放入单次调用。

        Args:
            prompt: 审查标准文本。
            documents: 文档序列。

        Returns:
            可单次调用时为 True。
        """
        total = estimate_tokens(SYSTEM_PROMPT) + estimate_tokens(prompt)
        total += sum(estimate_tokens(doc.markdown) for doc in documents)
        image_count = sum(len(doc.images) for doc in documents)
        total += image_count * estimate_image_tokens(self.vision_dpi)
        total += self.output_reserve_tokens
        return total <= self.context_window

    def _chunk_budget(self, prompt: str) -> int:
        """计算 map-reduce 模式单块可用的 token 预算。

        Args:
            prompt: 审查标准文本。

        Returns:
            单块 token 预算。

        Raises:
            ValueError: 预算小于 512 token。
        """
        budget = (
            self.context_window
            - self.output_reserve_tokens
            - estimate_tokens(SYSTEM_PROMPT)
            - estimate_tokens(prompt)
            - _BUDGET_MARGIN
        )
        if budget < _MIN_CHUNK_BUDGET:
            raise ValueError(
                f"上下文窗口过小，分块预算仅 {budget} token"
                f"（至少需要 {_MIN_CHUNK_BUDGET}）"
            )
        return budget

    def _review_single(
        self,
        prompt: str,
        documents: Sequence[PaperDocument],
        state: _RunState,
    ) -> ReviewResult:
        """执行 single 模式审查（首次 → 加大预算重发 → 抢救 → 修复重试）。

        严格解析与 map-reduce 一致启用嵌套上移（issues/limitations 嵌在
        verdict 内时无损上移）；抢救按原因（length/structure）区分标注。
        首次调用在引擎配置了 ``max_tokens`` 时显式携带，否则不传；显式
        配置时首次抛出 ``LlmLengthExhaustedError`` 视同空正文截断进入重发，
        未配置时维持客户端异常上抛的既有行为。
        加大预算重发抛 ``LlmError`` 时：拒图错误直接上抛以保留整篇视觉
        回退能力；已有严格可解析但截断的结果则补限制说明返回；否则对首次
        失败响应尝试 partialjson 抢救，仍不可得且确有失败输出可修复时走
        一次修复重试，普通网络错误且无输出可救时保持上抛。

        Args:
            prompt: 审查标准文本。
            documents: 送入本次调用的文档。
            state: 运行状态累计器。

        Returns:
            解析成功的 ReviewResult。

        Raises:
            LlmError: 拒图或不可恢复的普通 LLM 调用错误。
            ReviewParseError: 所有恢复手段均失败。
        """
        messages = build_messages(prompt, documents)
        self._emit("llm_plan", mode="single", batches=0)
        try:
            response = self.client.chat(messages, max_tokens=self.max_tokens)
        except LlmLengthExhaustedError:
            if self.max_tokens is None:
                raise
            response = None
        parsed: ReviewResult | None = None
        first_content = ""
        if response is not None:
            state.record(response)
            parsed = _try_clean_parse(response.content, allow_nested=True)
            if parsed is not None and response.finish_reason != "length":
                return parsed
            truncated = response.finish_reason == "length"
            first_content = response.content
        else:
            truncated = True
        parsed_fallback = parsed
        reason = "输出因长度限制截断" if truncated else "首次输出无法解析"
        state.repair_retries += 1
        try:
            second = self.client.chat(
                messages,
                max_tokens=_LENGTH_RETRY_MAX_TOKENS,
            )
        except LlmError as exc:
            if is_vision_rejection(exc):
                raise
            if parsed_fallback is not None:
                parsed_fallback.limitations.append(_TRUNCATED_LIMITATION)
                return parsed_fallback
            if isinstance(exc, LlmLengthExhaustedError) or first_content:
                first_cause: SalvageCause = (
                    "length" if truncated else "structure"
                )
                salvaged = salvage_review_json(
                    first_content,
                    cause=first_cause,
                )
                if salvaged is not None:
                    state.record_salvage(first_cause)
                    return salvaged[0]
            if not isinstance(exc, LlmLengthExhaustedError) and not (
                first_content
            ):
                raise
            return self._repair_single(
                messages,
                first_content,
                reason,
                state,
            )
        state.record(second)
        second_parsed = _try_clean_parse(second.content, allow_nested=True)
        if second_parsed is not None:
            if second.finish_reason == "length":
                second_parsed.limitations.append(_TRUNCATED_LIMITATION)
            return second_parsed
        if parsed_fallback is not None:
            parsed_fallback.limitations.append(_TRUNCATED_LIMITATION)
            return parsed_fallback
        second_cause: SalvageCause = (
            "length" if second.finish_reason == "length" else "structure"
        )
        salvaged = salvage_review_json(second.content, cause=second_cause)
        if salvaged is not None:
            state.record_salvage(second_cause)
            return salvaged[0]
        return self._repair_single(
            messages,
            second.content,
            reason,
            state,
        )

    def _repair_single(
        self,
        messages: Sequence[Mapping[str, Any]],
        failed_content: str,
        reason: str,
        state: _RunState,
    ) -> ReviewResult:
        """以失败输出为助手消息追加修复提示后重试一次。

        Args:
            messages: 原始消息序列。
            failed_content: 失败响应的 content。
            reason: 修复提示中的失败原因。
            state: 运行状态累计器。

        Returns:
            修复重试解析成功的 ReviewResult。

        Raises:
            ReviewParseError: 修复重试后输出仍无法解析。
        """
        state.repair_retries += 1
        repair_messages = [
            *messages,
            {"role": "assistant", "content": failed_content},
            {
                "role": "user",
                "content": _REPAIR_USER_TEMPLATE.format(reason=reason),
            },
        ]
        repair_response = self.client.chat(repair_messages)
        state.record(repair_response)
        repair_parsed = _try_clean_parse(
            repair_response.content,
            allow_nested=True,
        )
        if repair_parsed is not None:
            return repair_parsed
        raise ReviewParseError("修复重试后输出仍无法解析")

    def _checkpoint_key(
        self,
        prompt: str,
        chunk: PaperDocument,
        batch_context: str,
    ) -> str:
        """计算顶层批检查点 key（不含任何密钥）。

        Args:
            prompt: 审查标准文本。
            chunk: 顶层批次文档。
            batch_context: 该批次的上下文说明文本。

        Returns:
            sha256 十六进制 key。
        """
        model = getattr(self.client, "model", "") or ""
        effort = getattr(self.client, "reasoning_effort", "") or ""
        payload = {
            "version": CHECKPOINT_VERSION,
            "filename": chunk.filename,
            "role": chunk.role,
            "markdown_sha256": _sha256_text(chunk.markdown),
            "images": [
                {
                    "page_no": image.page_no,
                    "sha256": hashlib.sha256(image.png_bytes).hexdigest(),
                }
                for image in chunk.images
            ],
            "dpi": self.vision_dpi,
            "vision_enabled": bool(chunk.images),
            "model": str(model),
            "reasoning_effort": str(effort),
            "prompt_sha256": prompt_sha256(prompt),
            "system_prompt_sha256": _sha256_text(SYSTEM_PROMPT),
            "batch_context_sha256": _sha256_text(batch_context),
        }
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _load_checkpoint(
        self,
        key: str,
    ) -> tuple[ReviewResult, LlmUsage, tuple[str, ...], int] | None:
        """读取并校验批次检查点，命中时刷新 mtime。

        Args:
            key: 检查点 key。

        Returns:
            命中时为 ``(result, usage, raw_outputs, calls)``，否则 None。
        """
        if self.no_cache or self.checkpoint_dir is None:
            return None
        path = self.checkpoint_dir / f"{key}.json"
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        if data.get("version") != CHECKPOINT_VERSION:
            return None
        try:
            result = ReviewResult.model_validate(data.get("result"))
        except ValidationError:
            return None
        usage_raw = data.get("usage")
        usage = LlmUsage()
        if isinstance(usage_raw, Mapping):
            usage = LlmUsage(
                prompt_tokens=_safe_usage_int(usage_raw.get("prompt_tokens")),
                completion_tokens=_safe_usage_int(
                    usage_raw.get("completion_tokens")
                ),
            )
        raw_raw = data.get("raw_outputs")
        raw_outputs = (
            tuple(item for item in raw_raw if isinstance(item, str))
            if isinstance(raw_raw, list)
            else ()
        )
        calls_raw = data.get("calls")
        calls = _safe_usage_int(calls_raw)
        try:
            os.utime(path, None)
        except OSError:
            pass
        return result, usage, raw_outputs, calls

    def _store_checkpoint(
        self,
        key: str,
        result: ReviewResult,
        *,
        usage: LlmUsage,
        raw_outputs: tuple[str, ...],
        calls: int,
    ) -> None:
        """原子写入干净顶层批检查点，并按 LRU 清理超限缓存。

        Args:
            key: 检查点 key。
            result: 干净批次结果。
            usage: 该批 token 用量。
            raw_outputs: 该批模型原始返回。
            calls: 该批 LLM 调用次数。
        """
        if self.no_cache or self.checkpoint_dir is None:
            return
        directory = self.checkpoint_dir
        payload = {
            "version": CHECKPOINT_VERSION,
            "result": result.model_dump(),
            "usage": {
                "prompt_tokens": usage.prompt_tokens,
                "completion_tokens": usage.completion_tokens,
            },
            "raw_outputs": list(raw_outputs),
            "calls": calls,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        tmp_path = directory / f"{key}.{os.getpid()}.tmp"
        try:
            directory.mkdir(parents=True, exist_ok=True)
            tmp_path.write_text(
                json.dumps(payload, ensure_ascii=False),
                encoding="utf-8",
                newline="\n",
            )
            os.replace(tmp_path, directory / f"{key}.json")
        except OSError:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            return
        self._cleanup_checkpoints(directory)

    def _cleanup_checkpoints(self, directory: Path) -> None:
        """按 mtime 最旧优先清理检查点，直至目录总大小不超上限。

        Args:
            directory: 检查点目录。
        """
        entries: list[tuple[float, int, Path]] = []
        total = 0
        for path in directory.glob("*.json"):
            try:
                stat = path.stat()
            except OSError:
                continue
            entries.append((stat.st_mtime, stat.st_size, path))
            total += stat.st_size
        if total <= MAX_CHECKPOINT_BYTES:
            return
        entries.sort(key=lambda item: item[0])
        for _mtime, size, path in entries:
            if total <= MAX_CHECKPOINT_BYTES:
                break
            try:
                path.unlink()
            except OSError:
                continue
            total -= size

    def _split_chunks(
        self,
        chunk: PaperDocument,
        depth: int,
    ) -> list[PaperDocument] | None:
        """把批次单元按页锚点或 token 预算对半拆为两个子单元。

        Args:
            chunk: 当前批次单元。
            depth: 当前二分深度。

        Returns:
            两个子单元；已达最小单元或最大深度时返回 None。
        """
        if depth >= _MAX_SPLIT_DEPTH:
            return None
        segments = _split_pages(chunk.markdown)
        page_segments = [seg for seg in segments if seg[0] is not None]
        preamble = "".join(
            text for page_no, text in segments if page_no is None
        )
        if len(page_segments) >= 2:
            mid = len(page_segments) // 2
            groups = [page_segments[:mid], page_segments[mid:]]
            docs: list[PaperDocument] = []
            for position, group in enumerate(groups):
                markdown = "".join(text for _, text in group)
                if position == 0 and preamble:
                    markdown = preamble + markdown
                pages = {page_no for page_no, _ in group}
                images = tuple(
                    image for image in chunk.images if image.page_no in pages
                )
                docs.append(
                    PaperDocument(
                        role=chunk.role,
                        filename=chunk.filename,
                        markdown=markdown,
                        images=images,
                    )
                )
            return docs
        tokens = estimate_tokens(chunk.markdown)
        if tokens <= _MIN_SPLIT_TOKENS:
            return None
        budget = max(1024, tokens // 2)
        pieces = _chunk_markdown(chunk.markdown, budget)
        if len(pieces) >= 2:
            mid = (len(pieces) + 1) // 2
            texts = ["".join(pieces[:mid]), "".join(pieces[mid:])]
        else:
            text = chunk.markdown
            cut = max(len(text) // 2, 1)
            texts = [text[:cut], text[cut:]]
        return [
            PaperDocument(
                role=chunk.role,
                filename=chunk.filename,
                markdown=texts[0],
                images=chunk.images,
            ),
            PaperDocument(
                role=chunk.role,
                filename=chunk.filename,
                markdown=texts[1],
            ),
        ]

    def _salvage_unit(
        self,
        last_content: str | None,
        *,
        index: int,
        total: int,
        reason: str | None = None,
        cause: SalvageCause = "length",
    ) -> _UnitOutcome:
        """对失败响应执行 partialjson 逐条抢救。

        Args:
            last_content: 最后一次失败响应的 content。
            index: 顶层批序号。
            total: 顶层批总数。
            reason: 失败原因。
            cause: 抢救原因，``length`` 或 ``structure``。

        Returns:
            抢救结果或失败结果。
        """
        if last_content:
            salvaged = salvage_review_json(last_content, cause=cause)
            if salvaged is not None:
                result, discarded = salvaged
                prefix = (
                    f"第 {index}/{total} 批输出结构不符合约定 schema，"
                    "进入容错抢救："
                    if cause == "structure"
                    else f"第 {index}/{total} 批进入容错抢救："
                )
                self._emit(
                    "batch_progress",
                    index=index,
                    total=total,
                    phase="salvage",
                    detail=(
                        f"{prefix}"
                        f"保留 {len(result.issues)} 条完整问题、"
                        f"丢弃 {discarded} 条残缺条目"
                    ),
                    salvage_cause=cause,
                )
                return _UnitOutcome(
                    result=result,
                    clean=False,
                    salvaged=True,
                    last_content=last_content,
                    last_cause=cause,
                    salvage_cause=cause,
                )
        return _UnitOutcome(
            result=None,
            clean=False,
            last_content=last_content,
            reason=reason or "批次审查失败",
            last_cause=cause,
        )

    def _split_unit(
        self,
        prompt: str,
        doc_chunk: PaperDocument,
        *,
        index: int,
        total: int,
        batch_context: str,
        depth: int,
        state: _RunState,
        last_content: str | None,
        reason: str | None,
        last_cause: str | None = None,
    ) -> _UnitOutcome:
        """二分降批并递归执行子单元，本地确定性合并成功子结果。

        Args:
            prompt: 审查标准文本。
            doc_chunk: 当前批次单元。
            index: 顶层批序号。
            total: 顶层批总数。
            batch_context: 顶层批上下文文本。
            depth: 当前二分深度。
            state: 运行状态累计器。
            last_content: 最近一次失败响应 content。
            reason: 失败原因。
            last_cause: 最近一次失败响应的抢救原因。

        Returns:
            合并结果或抢救/失败结果。
        """
        sub_chunks = self._split_chunks(doc_chunk, depth)
        if sub_chunks is None:
            return self._salvage_unit(
                last_content,
                index=index,
                total=total,
                reason=reason,
                cause=_salvage_cause_or_default(last_cause),
            )
        sub_total = len(sub_chunks)
        self._emit(
            "batch_progress",
            index=index,
            total=total,
            phase="split",
            detail=(f"第 {index}/{total} 批正在二分降批：子批 1/{sub_total}"),
            sub_index=1,
            sub_total=sub_total,
        )
        valid_results: list[ReviewResult] = []
        lost_pages: list[tuple[int, ...]] = []
        any_salvaged = False
        any_lost = False
        latest_content = last_content
        latest_reason = reason
        latest_cause = last_cause
        salvage_cause: str | None = None
        for position, sub in enumerate(sub_chunks, start=1):
            self._emit(
                "batch_progress",
                index=index,
                total=total,
                phase="sub_batch",
                detail=(
                    f"第 {index}/{total} 批正在审查子批 {position}/{sub_total}"
                ),
                sub_index=position,
                sub_total=sub_total,
            )
            child = self._run_unit(
                prompt,
                sub,
                index=index,
                total=total,
                batch_context=batch_context,
                depth=depth + 1,
                state=state,
            )
            if child.last_content:
                latest_content = child.last_content
                latest_cause = child.last_cause
            if child.result is None:
                any_lost = True
                lost_pages.append(_chunk_pages(sub))
                if child.reason:
                    latest_reason = child.reason
                continue
            valid_results.append(child.result)
            if child.salvaged:
                any_salvaged = True
                if salvage_cause is None:
                    salvage_cause = child.salvage_cause
            if child.lost_pages:
                any_lost = True
                lost_pages.extend(child.lost_pages)
        if valid_results:
            merged = deterministic_merge(valid_results)
            clean = not any_lost and not any_salvaged
            return _UnitOutcome(
                result=merged,
                clean=clean,
                salvaged=any_salvaged,
                lost_pages=tuple(lost_pages),
                last_content=latest_content,
                reason=latest_reason,
                last_cause=latest_cause,
                salvage_cause=salvage_cause,
            )
        return self._salvage_unit(
            latest_content,
            index=index,
            total=total,
            reason=latest_reason,
            cause=_salvage_cause_or_default(latest_cause),
        )

    def _run_unit(
        self,
        prompt: str,
        doc_chunk: PaperDocument,
        *,
        index: int,
        total: int,
        batch_context: str,
        depth: int,
        state: _RunState,
    ) -> _UnitOutcome:
        """执行单元恢复链：首次 → 加大预算重发 → 降批二分 → 抢救。

        首次调用在引擎配置了 ``max_tokens`` 时显式携带，否则不传；重发
        预算固定 ``_LENGTH_RETRY_MAX_TOKENS``，不受该配置限制。
        首次或预算重发遇 ``LlmLengthExhaustedError`` 视同空正文截断：
        首次时继续加大预算重发，重发时进入二分；重发遇上下文超长同样
        二分；重发遇普通 ``LlmError`` 时先对首次失败内容做 partialjson
        抢救，抢救不出才判该单元失败；拒图错误保持上抛。

        Args:
            prompt: 审查标准文本。
            doc_chunk: 当前批次单元。
            index: 顶层批序号。
            total: 顶层批总数。
            batch_context: 顶层批上下文文本。
            depth: 当前二分深度。
            state: 运行状态累计器。

        Returns:
            本单元的处理结果。
        """
        self._check_cancel()
        messages = build_messages(
            prompt,
            [doc_chunk],
            batch_context=batch_context,
        )
        try:
            response = self.client.chat(messages, max_tokens=self.max_tokens)
        except LlmError as exc:
            if isinstance(exc, LlmLengthExhaustedError):
                response = None
            elif is_context_limit_error(exc):
                return self._split_unit(
                    prompt,
                    doc_chunk,
                    index=index,
                    total=total,
                    batch_context=batch_context,
                    depth=depth,
                    state=state,
                    last_content=None,
                    reason=str(exc),
                )
            elif is_vision_rejection(exc):
                raise
            else:
                return _UnitOutcome(reason=str(exc))
        last_cause: str | None = None
        if response is not None:
            state.record(response)
            parsed = _try_clean_parse(response.content, allow_nested=True)
            if parsed is not None and response.finish_reason != "length":
                return _UnitOutcome(result=parsed, clean=True)
            truncated = response.finish_reason == "length"
            last_content = response.content
            last_cause = "length" if truncated else "structure"
        else:
            truncated = True
            last_content = ""
            last_cause = "length"
        detail = (
            f"第 {index}/{total} 批输出截断，正在加大预算重试"
            if truncated
            else f"第 {index}/{total} 批输出无法解析，正在加大预算重试"
        )
        self._emit(
            "batch_progress",
            index=index,
            total=total,
            phase="retry",
            detail=detail,
        )
        state.repair_retries += 1
        try:
            retry_response = self.client.chat(
                messages,
                max_tokens=_LENGTH_RETRY_MAX_TOKENS,
            )
        except LlmError as exc:
            if is_vision_rejection(exc):
                raise
            if is_context_limit_error(exc) or isinstance(
                exc,
                LlmLengthExhaustedError,
            ):
                return self._split_unit(
                    prompt,
                    doc_chunk,
                    index=index,
                    total=total,
                    batch_context=batch_context,
                    depth=depth,
                    state=state,
                    last_content=last_content,
                    reason=str(exc),
                    last_cause=last_cause,
                )
            return self._salvage_unit(
                last_content,
                index=index,
                total=total,
                reason=str(exc),
                cause=_salvage_cause_or_default(last_cause),
            )
        state.record(retry_response)
        last_content = retry_response.content
        last_cause = (
            "length"
            if retry_response.finish_reason == "length"
            else "structure"
        )
        retry_parsed = _try_clean_parse(
            retry_response.content,
            allow_nested=True,
        )
        if retry_parsed is not None:
            if retry_response.finish_reason == "length":
                retry_parsed.limitations.append(_TRUNCATED_LIMITATION)
            return _UnitOutcome(result=retry_parsed, clean=True)
        return self._split_unit(
            prompt,
            doc_chunk,
            index=index,
            total=total,
            batch_context=batch_context,
            depth=depth,
            state=state,
            last_content=last_content,
            reason=None,
            last_cause=last_cause,
        )

    def _merge(
        self,
        partials: Sequence[ReviewResult],
        state: _RunState,
        *,
        merge_context: str | None = None,
    ) -> ReviewResult:
        """调用 LLM 合并部分结果，失败或超预算时走确定性兜底合并。

        Args:
            partials: 各分块的部分结果。
            state: 运行状态累计器。
            merge_context: 分批覆盖与调和说明，置于 JSON 负载之前。

        Returns:
            合并后的 ReviewResult。
        """
        payload = json.dumps(
            [part.model_dump() for part in partials],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        user_content = (
            f"{merge_context}\n\n## 各部分审查结果\n{payload}"
            if merge_context
            else payload
        )
        max_budget = max(
            2000,
            self.context_window - self.output_reserve_tokens,
        )
        if estimate_tokens(user_content) > max_budget * 0.6:
            state.merge_fallback = True
            merged = deterministic_merge(partials)
            merged.limitations.append(
                "合并输入超出预算，已采用确定性规则合并（未做 LLM 语义去重）"
            )
            return merged
        messages = [
            {"role": "system", "content": MERGE_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]
        try:
            response = self.client.chat(
                messages,
                max_tokens=_LENGTH_RETRY_MAX_TOKENS,
            )
        except LlmError as exc:
            state.merge_fallback = True
            state.warnings.append(f"合并调用失败，已使用确定性兜底合并：{exc}")
            merged = deterministic_merge(partials)
            merged.limitations.append(
                "合并调用失败，已使用确定性兜底合并（未做 LLM 语义去重）"
            )
            return merged
        state.record(response)
        try:
            return parse_review_json(response.content)
        except ReviewParseError as exc:
            deterministic = deterministic_merge(partials)
            merge_cause: SalvageCause = (
                "length" if response.finish_reason == "length" else "structure"
            )
            salvaged = salvage_review_json(
                response.content,
                cause=merge_cause,
            )
            if salvaged is not None and len(salvaged[0].issues) >= len(
                deterministic.issues
            ):
                return salvaged[0]
            state.merge_fallback = True
            state.warnings.append(
                f"合并结果解析失败，已使用确定性兜底合并：{exc}"
            )
            deterministic.limitations.append(
                "合并结果解析失败，已使用确定性兜底合并（未做 LLM 语义去重）"
            )
            return deterministic

    def review(
        self,
        prompt: str,
        documents: Sequence[PaperDocument],
    ) -> tuple[ReviewResult, ReviewMeta]:
        """审查给定文档集合。

        Args:
            prompt: 审查标准文本。
            documents: 文档序列，按顺序拼入上下文。

        Returns:
            元组 ``(result, meta)``。

        Raises:
            ValueError: map-reduce 模式下分块预算小于 512 token。
            ReviewParseError: single 模式解析与修复重试均失败。
            AllBatchesFailedError: map-reduce 全部顶层批次均失败。
            ReviewCancelled: 取消回调返回 True。
        """
        started = time.perf_counter()
        state = _RunState()
        total_images = sum(len(doc.images) for doc in documents)
        if total_images <= self.max_images_per_request and self._fits_single(
            prompt, documents
        ):
            for doc in documents:
                state.record_image_batch(doc)
            result = self._review_single(prompt, documents, state)
            return result, state.to_meta("single", planned_batches=0)
        budget = self._chunk_budget(prompt)
        if total_images == 0:
            chunks: list[PaperDocument] = []
            for doc in documents:
                for piece in _chunk_markdown(doc.markdown, budget):
                    chunks.append(
                        PaperDocument(
                            role=doc.role,
                            filename=doc.filename,
                            markdown=piece,
                        )
                    )
        else:
            chunks = _vision_chunks(
                documents,
                budget=budget,
                max_images=self.max_images_per_request,
                image_tokens=estimate_image_tokens(self.vision_dpi),
            )
        document_pages = _document_page_map(documents)
        global_context = _build_global_context(documents, document_pages)
        scopes = [
            BatchScope(
                index=index,
                total=len(chunks),
                filename=chunk.filename,
                pages=_chunk_pages(chunk),
                document_pages=document_pages.get(chunk.filename, ()),
            )
            for index, chunk in enumerate(chunks, start=1)
        ]
        state.planned_batches = len(chunks)
        state.text_batches = [(scope.filename, scope.pages) for scope in scopes]
        state.global_context_chars = len(global_context)
        self._emit("llm_plan", mode="map-reduce", batches=len(chunks))
        partials: list[ReviewResult] = []
        for chunk, scope in zip(chunks, scopes, strict=True):
            self._check_cancel()
            state.record_image_batch(chunk)
            batch_context = _batch_context_text(scope)
            if global_context:
                batch_context = f"{global_context}\n\n{batch_context}"
            key = self._checkpoint_key(prompt, chunk, batch_context)
            cached = self._load_checkpoint(key)
            if cached is not None:
                self._emit(
                    "batch_started",
                    index=scope.index,
                    total=scope.total,
                    document=chunk.filename,
                    pages=list(scope.pages),
                    cached_hint=True,
                )
                cached_result, cached_usage, cached_raw, _ = cached
                state.restore_cached(cached_usage, cached_raw)
                state.completed_batches += 1
                partials.append(cached_result)
                self._emit(
                    "batch_finished",
                    index=scope.index,
                    total=scope.total,
                    status="cached",
                    pages=list(scope.pages),
                    issues=len(cached_result.issues),
                )
                continue
            self._emit(
                "batch_started",
                index=scope.index,
                total=scope.total,
                document=chunk.filename,
                pages=list(scope.pages),
                cached_hint=False,
            )
            raw_start = len(state.raw_outputs)
            calls_start = state.calls
            prompt_start = state.prompt_tokens
            completion_start = state.completion_tokens
            outcome = self._run_unit(
                prompt,
                chunk,
                index=scope.index,
                total=scope.total,
                batch_context=batch_context,
                depth=0,
                state=state,
            )
            if outcome.result is None:
                reason = _redact_reason(outcome.reason)
                state.failed_batches.append(
                    {
                        "index": scope.index,
                        "document": chunk.filename,
                        "pages": list(scope.pages),
                        "reason": reason,
                    }
                )
                self._emit(
                    "batch_finished",
                    index=scope.index,
                    total=scope.total,
                    status="failed",
                    pages=list(scope.pages),
                    issues=0,
                )
                continue
            state.completed_batches += 1
            partials.append(outcome.result)
            if outcome.salvaged:
                state.record_salvage(
                    _salvage_cause_or_default(outcome.salvage_cause)
                )
            for lost in outcome.lost_pages:
                state.failed_batches.append(
                    {
                        "index": scope.index,
                        "document": chunk.filename,
                        "pages": list(lost),
                        "reason": "子批审查失败，对应页未纳入审查",
                    }
                )
            if outcome.lost_pages:
                status = "failed"
            elif outcome.salvaged:
                status = "salvaged"
            else:
                status = "ok"
            if outcome.clean:
                batch_usage = LlmUsage(
                    prompt_tokens=state.prompt_tokens - prompt_start,
                    completion_tokens=(
                        state.completion_tokens - completion_start
                    ),
                )
                self._store_checkpoint(
                    key,
                    outcome.result,
                    usage=batch_usage,
                    raw_outputs=tuple(state.raw_outputs[raw_start:]),
                    calls=state.calls - calls_start,
                )
            finish_extra: dict[str, Any] = {}
            if status == "salvaged":
                finish_extra["salvage_cause"] = _salvage_cause_or_default(
                    outcome.salvage_cause
                )
            self._emit(
                "batch_finished",
                index=scope.index,
                total=scope.total,
                status=status,
                pages=list(scope.pages),
                issues=len(outcome.result.issues),
                **finish_extra,
            )
        partial = bool(state.failed_batches)
        if not partials:
            failed_desc = "；".join(
                f"第 {item['index']} 批（{item['document']} "
                f"第 {_format_page_ranges(item['pages'])} 页）"  # type: ignore[arg-type]
                for item in state.failed_batches
            )
            message = "全部批次审查失败"
            if failed_desc:
                message = f"{message}：{failed_desc}"
            raise AllBatchesFailedError(
                message,
                raw_outputs=tuple(state.raw_outputs),
                usage=state.to_usage(),
                failed_batches=tuple(state.failed_batches),
                duration_s=time.perf_counter() - started,
                calls=state.calls,
            )
        merge_context = _merge_context_text(
            scopes,
            document_pages,
            global_context=global_context,
        )
        self._emit(
            "merge_started",
            total=len(chunks),
            succeeded=len(partials),
            failed=len(state.failed_batches),
        )
        result = self._merge(partials, state, merge_context=merge_context)
        self._emit("merge_finished", fallback=state.merge_fallback)
        return result, state.to_meta(
            "map-reduce",
            partial=partial,
            planned_batches=len(chunks),
        )
