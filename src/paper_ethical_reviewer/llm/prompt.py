"""审查提示词加载与消息拼装。"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from paper_ethical_reviewer.render import PageImage, image_data_url

DEFAULT_PROMPT_PATH = (
    Path(__file__).resolve().parent.parent / "defaults" / "default_prompt.md"
)

SYSTEM_PROMPT = (
    "你是学术论文伦理审查助手。请依据用户消息中“审查标准”一节，审查给定的"
    "论文文本（正文与补充材料）及页面渲染图像（如有）。\n"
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
    "3. evidence.quote 必须逐字摘自给定的论文文本或页面图像中可辨识的"
    "原文标注，不得改写、翻译或编造。\n"
    '4. evidence.location 写文档名与页码/章节/图表号（如 "p.5 Fig.3"）；'
    'evidence.document 写文档文件名（如 "main.pdf"）；不得编造不存在的位置'
    "或引文。\n"
    "5. limitations 列出因材料或工具限制未能执行的检查与原因，"
    "无则输出 []；当用户消息给出批次上下文时，limitations 只写本批"
    "材料/能力边界，不得声称全文未提供或跨页缺失。\n"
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
        images: 与页码锚点对应的页面渲染图像；空表示纯文本。
    """

    role: str
    filename: str
    markdown: str
    images: tuple[PageImage, ...] = ()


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


_PAGE_ANCHOR_RE = re.compile(r"<!--\s*page:\s*(\d+)\s*-->")


def _split_pages(markdown: str) -> list[tuple[int | None, str]]:
    """按页码锚点把 Markdown 拆为（页码, 文本）段。

    Args:
        markdown: 含 ``<!-- page: N -->`` 锚点的 Markdown。

    Returns:
        段列表；首段页码为 None（锚点前的前言）。
    """
    matches = list(_PAGE_ANCHOR_RE.finditer(markdown))
    if not matches:
        return [(None, markdown)]
    segments: list[tuple[int | None, str]] = []
    preamble = markdown[: matches[0].start()]
    if preamble:
        segments.append((None, preamble))
    for index, match in enumerate(matches):
        end = (
            matches[index + 1].start()
            if index + 1 < len(matches)
            else len(markdown)
        )
        segments.append((int(match.group(1)), markdown[match.start() : end]))
    return segments


def _image_part(image: PageImage) -> dict[str, Any]:
    """构造单个图像内容部分。

    Args:
        image: 页面图像。

    Returns:
        OpenAI 兼容的 ``image_url`` 内容部分。
    """
    return {
        "type": "image_url",
        "image_url": {"url": image_data_url(image.png_bytes)},
    }


def _document_parts(doc: PaperDocument) -> list[dict[str, Any]]:
    """把单份文档拼为图文交错的内容部分列表。

    Args:
        doc: 论文文档。

    Returns:
        内容部分列表；无图像时为单个文本部分。
    """
    if not doc.images:
        text = (
            f"<<<DOC role={doc.role} file={doc.filename}>>>\n"
            f"{doc.markdown.strip()}\n"
            "<<<END DOC>>>"
        )
        return [{"type": "text", "text": text}]
    by_page: dict[int, list[PageImage]] = {}
    for image in doc.images:
        by_page.setdefault(image.page_no, []).append(image)
    parts: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": f"<<<DOC role={doc.role} file={doc.filename}>>>\n",
        }
    ]
    used_pages: set[int] = set()
    for page_no, text in _split_pages(doc.markdown):
        if text:
            parts.append({"type": "text", "text": text})
        if page_no is None:
            continue
        for image in by_page.get(page_no, []):
            used_pages.add(page_no)
            parts.append(
                {
                    "type": "text",
                    "text": (f"[页面图像：{doc.filename} 第 {page_no} 页]\n"),
                }
            )
            parts.append(_image_part(image))
    for page_no in sorted(set(by_page) - used_pages):
        for image in by_page[page_no]:
            parts.append(
                {
                    "type": "text",
                    "text": (f"[页面图像：{doc.filename} 第 {page_no} 页]\n"),
                }
            )
            parts.append(_image_part(image))
    parts.append({"type": "text", "text": "\n<<<END DOC>>>"})
    return parts


_BATCH_OUTPUT_REMINDER = (
    "\n\n## 输出提醒\n"
    "只输出一个 JSON 对象：顶层必须包含 verdict、issues、limitations "
    "三个字段；verdict 仅含 risk_level 与 summary，"
    "issues 与 limitations 不得嵌套在 verdict 内。"
    '结构示例：{"verdict": {"risk_level": "none", "summary": "..."}, '
    '"issues": [], "limitations": [...]}'
)


def build_messages(
    prompt: str,
    documents: Sequence[PaperDocument],
    *,
    batch_context: str | None = None,
) -> list[dict[str, Any]]:
    """拼装 system 与 user 消息。

    无任何页面图像时 user ``content`` 为纯文本字符串（与旧版完全一致）；
    含页面图像时为图文交错的内容部分数组，图像紧跟对应页码锚点文本。

    Args:
        prompt: 审查标准文本。
        documents: 论文文档序列，按传入顺序拼接。
        batch_context: 可选的批次上下文说明（map-reduce 分批时注入），
            置于审查标准之后、论文文本之前。

    Returns:
        含 system 与 user 两条消息的列表。
    """
    context = f"\n\n{batch_context.strip()}" if batch_context else ""
    tail = _BATCH_OUTPUT_REMINDER if batch_context else ""
    if not any(doc.images for doc in documents):
        blocks = [
            f"<<<DOC role={doc.role} file={doc.filename}>>>\n"
            f"{doc.markdown.strip()}\n"
            "<<<END DOC>>>"
            for doc in documents
        ]
        user_content = (
            f"## 审查标准\n{prompt}{context}\n\n## 论文文本\n"
            + "\n\n".join(blocks)
            + tail
        )
        return [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]
    parts: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": f"## 审查标准\n{prompt}{context}\n\n## 论文文本\n",
        }
    ]
    for index, doc in enumerate(documents):
        if index > 0:
            parts.append({"type": "text", "text": "\n\n"})
        parts.extend(_document_parts(doc))
    if tail:
        parts.append({"type": "text", "text": tail})
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": parts},
    ]
