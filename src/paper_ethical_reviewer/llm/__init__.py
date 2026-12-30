"""LLM 审查层：结构化 schema、提示词、OpenAI 兼容客户端与审查编排。"""

from paper_ethical_reviewer.llm.client import (
    LlmClient,
    LlmError,
    LlmResponse,
    LlmUsage,
)
from paper_ethical_reviewer.llm.prompt import (
    SYSTEM_PROMPT,
    PaperDocument,
    PromptError,
    build_messages,
    load_prompt,
    prompt_sha256,
)
from paper_ethical_reviewer.llm.review import (
    MERGE_SYSTEM_PROMPT,
    AllBatchesFailedError,
    ReviewCancelled,
    ReviewEngine,
    ReviewMeta,
    ReviewParseError,
    ingest_review_json,
    parse_review_json,
    salvage_review_json,
)
from paper_ethical_reviewer.llm.schema import (
    Evidence,
    Issue,
    ReviewResult,
    Verdict,
)

__all__ = [
    "MERGE_SYSTEM_PROMPT",
    "SYSTEM_PROMPT",
    "AllBatchesFailedError",
    "Evidence",
    "Issue",
    "LlmClient",
    "LlmError",
    "LlmResponse",
    "LlmUsage",
    "PaperDocument",
    "PromptError",
    "ReviewCancelled",
    "ReviewEngine",
    "ReviewMeta",
    "ReviewParseError",
    "ReviewResult",
    "Verdict",
    "build_messages",
    "ingest_review_json",
    "load_prompt",
    "parse_review_json",
    "prompt_sha256",
    "salvage_review_json",
]
