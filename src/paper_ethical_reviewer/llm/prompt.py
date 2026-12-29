"""审查提示词加载与消息拼装。"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PROMPT_PATH = (
    Path(__file__).resolve().parent.parent / "defaults" / "default_prompt.md"
)

SYSTEM_PROMPT = (
    "你是学术论文伦理审查助手。请依据用户消息中“审查标准”一节，审查给定的"
    "论文文本（正文与补充材料）。\n"
    "只输出一个 JSON 对象，不得输出 JSON 以外的任何文字，不得使用 Markdown "
    "代码块围栏。\n"
    "JSON 结构必须严格为：\n"
    '{"verdict": {"risk_level": "high|medium|low|none", '
    '"summary": "总体结论（中文）"}, '
    '"issues": [{"category": "", "severity": "critical|major|minor", '
    '"evidence_grade": "A|B|C|D", '
    '"title": "", "description": "", '
    '"evidence": [{"document": "", "location": "", "quote": ""}], '
    '"rationale": "", "suggestion": ""}], '
    '"limitations": ["..."]}\n'
    "要求：\n"
    "1. verdict.risk_level 只能是 high、medium、low、none 之一；"
    "severity 只能是 critical、major、minor 之一；"
    "evidence_grade 只能取 A、B、C、D 之一。\n"
    "2. 若未发现问题，issues 为空数组 []。\n"
    "3. evidence.quote 必须逐字摘自给定的论文文本，不得改写、翻译或编造。\n"
    '4. evidence.location 写文档名与页码/章节/图表号（如 "p.5 Fig.3"）；'
    'evidence.document 写文档文件名（如 "main.pdf"）；不得编造不存在的位置'
    "或引文。\n"
    "5. limitations 列出因材料或工具限制未能执行的检查与原因，"
    "无则输出 []。\n"
    "6. 审查标准以用户消息中的“审查标准”一节为准。"
)


class PromptError(ValueError):
    """提示词加载或校验失败。"""


@dataclass(frozen=True)
class PaperDocument:
    """送入 LLM 的单份论文文本。

    Attributes:
        role: 文档角色，``"main"`` 或 ``"si"``。
        filename: 仅文件名，如 ``"main.pdf"``。
        markdown: 含 ``<!-- page: N -->`` 页码锚点的 Markdown 文本。
    """

    role: str
    filename: str
    markdown: str


def load_prompt(
    *,
    prompt_text: str | None = None,
    prompt_file: Path | None = None,
) -> str:
    """加载审查标准文本。

    Args:
        prompt_text: 命令行直接给出的提示词文本。
        prompt_file: 提示词文件路径，按 UTF-8 读取。

    Returns:
        去掉首尾空白后的提示词文本。

    Raises:
        PromptError: 同时给出文本与文件、内容为空或文件不存在/不可读。
    """
    if prompt_text is not None and prompt_file is not None:
        raise PromptError("prompt_text 与 prompt_file 不能同时指定")
    if prompt_text is not None:
        text = prompt_text
    else:
        path = DEFAULT_PROMPT_PATH if prompt_file is None else Path(prompt_file)
        if not path.is_file():
            raise PromptError(f"提示词文件不存在：{path}")
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise PromptError(f"读取提示词文件失败：{path}：{exc}") from exc
    if not text.strip():
        raise PromptError("提示词内容为空")
    return text.strip()


def prompt_sha256(prompt: str) -> str:
    """返回提示词的 UTF-8 sha256 十六进制摘要。

    Args:
        prompt: 提示词文本。

    Returns:
        64 位十六进制摘要字符串。
    """
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def build_messages(
    prompt: str,
    documents: Sequence[PaperDocument],
) -> list[dict[str, str]]:
    """拼装 system 与 user 消息。

    Args:
        prompt: 审查标准文本。
        documents: 论文文档序列，按传入顺序拼接。

    Returns:
        含 system 与 user 两条消息的列表。
    """
    blocks = [
        f"<<<DOC role={doc.role} file={doc.filename}>>>\n"
        f"{doc.markdown.strip()}\n"
        "<<<END DOC>>>"
        for doc in documents
    ]
    user_content = f"## 审查标准\n{prompt}\n\n## 论文文本\n" + "\n\n".join(
        blocks
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]
