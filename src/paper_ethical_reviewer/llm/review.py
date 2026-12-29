"""单次 / map-reduce 审查编排与结构化输出解析。"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from pydantic import ValidationError

from paper_ethical_reviewer.llm.client import LlmClient, LlmResponse, LlmUsage
from paper_ethical_reviewer.llm.prompt import (
    SYSTEM_PROMPT,
    PaperDocument,
    _split_pages,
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
    image_batches: tuple[tuple[str, tuple[int, ...]], ...] = ()
    text_batches: tuple[tuple[str, tuple[int, ...]], ...] = ()
    global_context_chars: int = 0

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

    仅处理 ``{"verdict": {risk_level, summary, issues, limitations}}``
    这一种批次常见结构，且不丢弃任何字段；其他畸形输出返回 None，
    仍交给原有修复重试流程。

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
    if not isinstance(data, dict) or set(data) != {"verdict"}:
        return None
    verdict = data.get("verdict")
    if not isinstance(verdict, dict):
        return None
    required = {"risk_level", "summary", "issues", "limitations"}
    if not required <= set(verdict) or not set(verdict) <= required:
        return None
    normalized = {
        "verdict": {
            "risk_level": verdict["risk_level"],
            "summary": verdict["summary"],
        },
        "issues": verdict["issues"],
        "limitations": verdict["limitations"],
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
    image_batches: list[tuple[str, tuple[int, ...]]] = field(
        default_factory=list
    )
    text_batches: list[tuple[str, tuple[int, ...]]] = field(
        default_factory=list
    )
    global_context_chars: int = 0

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
            image_batches=tuple(self.image_batches),
            text_batches=tuple(self.text_batches),
            global_context_chars=self.global_context_chars,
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
    ) -> None:
        """初始化审查引擎。

        Args:
            client: LLM 客户端。
            context_window: 模型上下文窗口 token 数。
            output_reserve_tokens: 为模型输出预留的 token 数。
            max_images_per_request: 单次请求图像数上限（1~10）。
            vision_dpi: 视觉渲染 DPI，用于图像 token 估算。

        Raises:
            ValueError: 图像数上限不在 1~10 之间。
        """
        if (
            isinstance(max_images_per_request, bool)
            or not 1 <= max_images_per_request <= MAX_IMAGES_HARD_LIMIT
        ):
            raise ValueError(
                f"max_images_per_request 仅允许 1~"
                f"{MAX_IMAGES_HARD_LIMIT}，收到: {max_images_per_request!r}"
            )
        self.client = client
        self.context_window = context_window
        self.output_reserve_tokens = output_reserve_tokens
        self.max_images_per_request = max_images_per_request
        self.vision_dpi = vision_dpi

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

    def _review_chunk(
        self,
        prompt: str,
        documents: Sequence[PaperDocument],
        state: _RunState,
        *,
        batch_context: str | None = None,
    ) -> ReviewResult:
        """执行一次（含至多一次修复重试）的审查调用。

        Args:
            prompt: 审查标准文本。
            documents: 送入本次调用的文档。
            state: 运行状态累计器。
            batch_context: 可选的批次上下文说明。

        Returns:
            解析成功的 ReviewResult。

        Raises:
            ReviewParseError: 首次解析与修复重试均失败。
        """
        messages = build_messages(
            prompt,
            documents,
            batch_context=batch_context,
        )
        response = self.client.chat(messages)
        state.record(response)
        try:
            return parse_review_json(response.content)
        except ReviewParseError as exc:
            if batch_context is not None:
                normalized = _normalize_nested_batch_result(response.content)
                if normalized is not None:
                    try:
                        return parse_review_json(normalized)
                    except ReviewParseError:
                        pass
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
        *,
        merge_context: str | None = None,
    ) -> ReviewResult:
        """调用 LLM 合并部分结果，解析失败时走确定性兜底合并。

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
            indent=2,
        )
        user_content = (
            f"{merge_context}\n\n## 各部分审查结果\n{payload}"
            if merge_context
            else payload
        )
        messages = [
            {"role": "system", "content": MERGE_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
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
        total_images = sum(len(doc.images) for doc in documents)
        if total_images <= self.max_images_per_request and self._fits_single(
            prompt, documents
        ):
            for doc in documents:
                state.record_image_batch(doc)
            result = self._review_chunk(prompt, documents, state)
            return result, state.to_meta("single")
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
        state.text_batches = [(scope.filename, scope.pages) for scope in scopes]
        state.global_context_chars = len(global_context)
        partials: list[ReviewResult] = []
        for chunk, scope in zip(chunks, scopes, strict=True):
            state.record_image_batch(chunk)
            batch_context = _batch_context_text(scope)
            if global_context:
                batch_context = f"{global_context}\n\n{batch_context}"
            partials.append(
                self._review_chunk(
                    prompt,
                    [chunk],
                    state,
                    batch_context=batch_context,
                )
            )
        merge_context = _merge_context_text(
            scopes,
            document_pages,
            global_context=global_context,
        )
        result = self._merge(partials, state, merge_context=merge_context)
        return result, state.to_meta("map-reduce")
