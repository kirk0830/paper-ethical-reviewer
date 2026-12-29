"""单次 / map-reduce 审查编排与结构化输出解析。"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from pydantic import ValidationError

from paper_ethical_reviewer.llm.client import LlmClient, LlmResponse, LlmUsage
from paper_ethical_reviewer.llm.prompt import (
    SYSTEM_PROMPT,
    PaperDocument,
    build_messages,
)
from paper_ethical_reviewer.llm.schema import (
    Issue,
    ReviewResult,
    RiskLevel,
    Verdict,
)

_REPAIR_USER_TEMPLATE = (
    "上面的输出无法解析为合法 JSON（原因：{reason}）。"
    "请只输出符合要求的 JSON 对象。"
)
_CHAR_OVERLAP = 200
_BUDGET_MARGIN = 256
_MIN_CHUNK_BUDGET = 512
_SUMMARY_LIMIT = 1000
_QUOTE_KEY_LIMIT = 80
_RISK_ORDER: dict[RiskLevel, int] = {
    "none": 0,
    "low": 1,
    "medium": 2,
    "high": 3,
}

MERGE_SYSTEM_PROMPT = (
    "你是学术论文伦理审查助手。用户消息给出同一篇论文分段审查得到的多个"
    "部分结果（JSON 数组）。请合并为一个结果：\n"
    "1. 只合并去重，不得新增任何问题或证据，不得编造引文。\n"
    "2. 重复问题只保留一条，保留其中最严重的 severity（critical > major "
    "> minor），evidence_grade 取更强等级（A > B > C > D）。\n"
    "3. 不得丢弃任何有效问题；每条问题保留其 evidence_grade。\n"
    "4. limitations 取各部分并集去重（保持出现顺序），不得丢弃。\n"
    "5. 重新计算 verdict.risk_level（取各部分最高）与 verdict.summary"
    "（中文总体结论）。\n"
    "6. 只输出一个 JSON 对象，不得输出 JSON 以外的文字或代码块围栏，"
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


@dataclass(frozen=True)
class ReviewMeta:
    """一次审查运行的元信息。

    Attributes:
        mode: 实际执行模式，``"single"`` 或 ``"map-reduce"``。
        calls: 总 LLM 调用次数（含修复与合并）。
        usage: 所有调用的 token 用量之和。
        repair_retries: 解析失败后的修复重试次数。
        raw_outputs: 每次调用返回的原始 content，按调用顺序。
        warnings: 运行告警。
    """

    mode: str
    calls: int
    usage: LlmUsage
    repair_retries: int
    raw_outputs: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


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
class _RunState:
    """一次审查运行期间的可变累计状态。"""

    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    repair_retries: int = 0
    raw_outputs: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def record(self, response: LlmResponse) -> None:
        """记录一次成功的 LLM 调用。

        Args:
            response: 客户端返回的响应。
        """
        self.calls += 1
        self.prompt_tokens += response.usage.prompt_tokens
        self.completion_tokens += response.usage.completion_tokens
        self.raw_outputs.append(response.content)

    def to_meta(self, mode: str) -> ReviewMeta:
        """生成不可变的元信息。

        Args:
            mode: 实际执行模式。

        Returns:
            ReviewMeta 实例。
        """
        return ReviewMeta(
            mode=mode,
            calls=self.calls,
            usage=LlmUsage(
                prompt_tokens=self.prompt_tokens,
                completion_tokens=self.completion_tokens,
            ),
            repair_retries=self.repair_retries,
            raw_outputs=tuple(self.raw_outputs),
            warnings=tuple(self.warnings),
        )


class ReviewEngine:
    """按上下文预算自动选择单次或 map-reduce 的审查编排器。"""

    def __init__(
        self,
        client: LlmClient,
        *,
        context_window: int = 128000,
        output_reserve_tokens: int = 4000,
    ) -> None:
        """初始化审查引擎。

        Args:
            client: LLM 客户端。
            context_window: 模型上下文窗口 token 数。
            output_reserve_tokens: 为模型输出预留的 token 数。
        """
        self.client = client
        self.context_window = context_window
        self.output_reserve_tokens = output_reserve_tokens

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

    def _review_chunk(
        self,
        prompt: str,
        documents: Sequence[PaperDocument],
        state: _RunState,
    ) -> ReviewResult:
        """执行一次（含至多一次修复重试）的审查调用。

        Args:
            prompt: 审查标准文本。
            documents: 送入本次调用的文档。
            state: 运行状态累计器。

        Returns:
            解析成功的 ReviewResult。

        Raises:
            ReviewParseError: 首次解析与修复重试均失败。
        """
        messages = build_messages(prompt, documents)
        response = self.client.chat(messages)
        state.record(response)
        try:
            return parse_review_json(response.content)
        except ReviewParseError as exc:
            state.repair_retries += 1
            repair_messages = [
                *messages,
                {"role": "assistant", "content": response.content},
                {
                    "role": "user",
                    "content": _REPAIR_USER_TEMPLATE.format(reason=exc),
                },
            ]
            repair_response = self.client.chat(repair_messages)
            state.record(repair_response)
            try:
                return parse_review_json(repair_response.content)
            except ReviewParseError as second:
                raise ReviewParseError(
                    f"修复重试后输出仍无法解析：{second}"
                ) from second

    def _merge(
        self,
        partials: Sequence[ReviewResult],
        state: _RunState,
    ) -> ReviewResult:
        """调用 LLM 合并部分结果，解析失败时走确定性兜底合并。

        Args:
            partials: 各分块的部分结果。
            state: 运行状态累计器。

        Returns:
            合并后的 ReviewResult。
        """
        payload = json.dumps(
            [part.model_dump() for part in partials],
            ensure_ascii=False,
            indent=2,
        )
        messages = [
            {"role": "system", "content": MERGE_SYSTEM_PROMPT},
            {"role": "user", "content": payload},
        ]
        response = self.client.chat(messages)
        state.record(response)
        try:
            return parse_review_json(response.content)
        except ReviewParseError as exc:
            state.warnings.append(
                f"合并结果解析失败，已使用确定性兜底合并：{exc}"
            )
            return deterministic_merge(partials)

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
            ReviewParseError: 解析与修复重试均失败。
        """
        state = _RunState()
        if self._fits_single(prompt, documents):
            result = self._review_chunk(prompt, documents, state)
            return result, state.to_meta("single")
        budget = self._chunk_budget(prompt)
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
        partials = [
            self._review_chunk(prompt, [chunk], state) for chunk in chunks
        ]
        result = self._merge(partials, state)
        return result, state.to_meta("map-reduce")
