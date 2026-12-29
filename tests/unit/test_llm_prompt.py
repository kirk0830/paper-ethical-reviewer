"""提示词加载与消息拼装单元测试。"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from paper_ethical_reviewer.llm.prompt import (
    DEFAULT_PROMPT_PATH,
    SYSTEM_PROMPT,
    PaperDocument,
    PromptError,
    build_messages,
    load_prompt,
    prompt_sha256,
)


def test_default_prompt_loads() -> None:
    """未指定覆盖时加载适配版默认提示词。"""
    prompt = load_prompt()
    assert prompt == DEFAULT_PROMPT_PATH.read_text(encoding="utf-8").strip()
    assert "材料与能力边界" in prompt
    assert "limitations" in prompt
    assert "evidence_grade" in prompt
    for token in ("`A` =", "`B` =", "`C` =", "`D` ="):
        assert token in prompt
    assert "不得声称" in prompt
    assert "审查判据" in prompt


def test_prompt_text_override() -> None:
    """prompt_text 覆盖默认提示词。"""
    assert load_prompt(prompt_text="  自定义标准  ") == "自定义标准"


def test_prompt_file_override(tmp_path: Path) -> None:
    """prompt_file 按 UTF-8 读取并覆盖默认提示词。"""
    path = tmp_path / "prompt.md"
    path.write_text("新的审查标准\n", encoding="utf-8")
    assert load_prompt(prompt_file=path) == "新的审查标准"


def test_both_text_and_file_raises(tmp_path: Path) -> None:
    """同时给出 prompt_text 与 prompt_file 抛出 PromptError。"""
    path = tmp_path / "prompt.md"
    path.write_text("标准", encoding="utf-8")
    with pytest.raises(PromptError):
        load_prompt(prompt_text="文本", prompt_file=path)


@pytest.mark.parametrize("text", ["", "   ", "\n\t "])
def test_blank_prompt_raises(text: str) -> None:
    """空或纯空白提示词抛出 PromptError。"""
    with pytest.raises(PromptError):
        load_prompt(prompt_text=text)


def test_missing_prompt_file_raises(tmp_path: Path) -> None:
    """提示词文件不存在抛出 PromptError。"""
    with pytest.raises(PromptError):
        load_prompt(prompt_file=tmp_path / "missing.md")


def test_prompt_sha256_stable() -> None:
    """prompt_sha256 等于 UTF-8 编码内容的 sha256，且重复调用稳定。"""
    prompt = "审查标准"
    expected = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    assert prompt_sha256(prompt) == expected
    assert prompt_sha256(prompt) == prompt_sha256(prompt)


def test_build_messages_structure_and_order() -> None:
    """消息列表含 system/user，且文档按传入顺序用分隔符包裹。"""
    docs = [
        PaperDocument(
            role="main",
            filename="main.pdf",
            markdown="<!-- page: 1 -->\n正文",
        ),
        PaperDocument(
            role="si",
            filename="si.pdf",
            markdown="<!-- page: 1 -->\n补充",
        ),
    ]
    messages = build_messages("审查标准文本", docs)
    assert [m["role"] for m in messages] == ["system", "user"]
    assert messages[0]["content"] == SYSTEM_PROMPT
    user = messages[1]["content"]
    assert user.startswith("## 审查标准\n审查标准文本\n\n## 论文文本\n")
    main_marker = "<<<DOC role=main file=main.pdf>>>"
    si_marker = "<<<DOC role=si file=si.pdf>>>"
    assert user.count("<<<END DOC>>>") == 2
    assert main_marker in user
    assert si_marker in user
    assert user.index(main_marker) < user.index(si_marker)
    assert main_marker + "\n<!-- page: 1 -->\n正文\n<<<END DOC>>>" in user
    assert si_marker + "\n<!-- page: 1 -->\n补充\n<<<END DOC>>>" in user


def test_default_prompt_multimodal_criteria_and_honest_boundary() -> None:
    """默认提示词含图像审查判据且保留诚实边界，不再文本-only。"""
    prompt = load_prompt()
    for forbidden in (
        "不提供原始图像像素",
        "文本级核查",
        "文本审查标准",
        "无原始图像像素",
    ):
        assert forbidden not in prompt
    for token in (
        "页面渲染图像",
        "坐标轴",
        "图例",
        "趋势",
        "图注",
        "复用",
        "拼接",
        "旋转",
        "镜像",
        "图内文字",
        "视觉层面",
        "已提供页面渲染图像",
        "无像素级算法取证工具",
    ):
        assert token in prompt
    for boundary in (
        "像素级",
        "差分图",
        "标记图",
        "噪声",
        "不得声称",
        "无法联网",
        "已经运行程序",
    ):
        assert boundary in prompt


def test_system_prompt_contains_schema_hints() -> None:
    """系统提示词包含固定 JSON 结构与证据规则要点。"""
    assert "只输出一个 JSON 对象" in SYSTEM_PROMPT
    assert "代码块围栏" in SYSTEM_PROMPT
    assert "页面渲染图像" in SYSTEM_PROMPT
    assert "逐字" in SYSTEM_PROMPT
    for token in (
        '"verdict"',
        '"risk_level"',
        "high|medium|low|none",
        "critical|major|minor",
        '"evidence"',
        '"document"',
        '"location"',
        '"quote"',
        "逐字",
        '"evidence_grade"',
        "A|B|C|D",
        '"limitations"',
    ):
        assert token in SYSTEM_PROMPT


def _page_image(page_no: int, marker: bytes = b"PNG") -> object:
    """构造用于消息拼装的合成页面图像。

    Args:
        page_no: 页码。
        marker: PNG 字节内容。

    Returns:
        PageImage 实例。
    """
    from paper_ethical_reviewer.render import PageImage

    return PageImage(
        page_no=page_no,
        png_bytes=b"\x89PNG\r\n\x1a\n" + marker,
        width_px=10,
        height_px=10,
        dpi=150,
    )


def test_build_messages_without_images_keeps_string_content() -> None:
    """无图像时 user content 仍为纯文本字符串。"""
    doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="<!-- page: 1 -->\n正文",
    )
    messages = build_messages("标准", [doc])
    assert isinstance(messages[1]["content"], str)


def test_build_messages_interleaves_images_by_page_anchor() -> None:
    """含图像时 user content 为 parts 数组，图像紧跟对应页码文本。"""
    doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown=(
            "<!-- page: 1 -->\n第一页文本\n<!-- page: 2 -->\n第二页文本\n"
        ),
        images=(_page_image(2), _page_image(1)),
    )
    messages = build_messages("标准", [doc])
    content = messages[1]["content"]
    assert isinstance(content, list)
    texts = [part["text"] for part in content if part["type"] == "text"]
    joined = "".join(texts)
    assert "## 审查标准\n标准" in joined
    assert "<<<DOC role=main file=main.pdf>>>" in joined
    assert "<<<END DOC>>>" in joined
    assert "第一页文本" in joined
    assert "第二页文本" in joined
    image_parts = [part for part in content if part["type"] == "image_url"]
    assert len(image_parts) == 2
    for part in image_parts:
        assert part["image_url"]["url"].startswith("data:image/png;base64,")
    p1_label = next(
        index
        for index, part in enumerate(content)
        if part["type"] == "text" and "第 1 页" in part["text"]
    )
    p2_label = next(
        index
        for index, part in enumerate(content)
        if part["type"] == "text" and "第 2 页" in part["text"]
    )
    assert content[p1_label + 1]["type"] == "image_url"
    assert content[p2_label + 1]["type"] == "image_url"
    assert p1_label < p2_label
    assert "第一页文本" in "".join(
        part["text"] for part in content[:p1_label] if part["type"] == "text"
    )


def test_build_messages_mixed_documents_with_and_without_images() -> None:
    """主文含图、SI 无图时两者依次进入 parts。"""
    main_doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="<!-- page: 1 -->\n主文",
        images=(_page_image(1),),
    )
    si_doc = PaperDocument(
        role="si",
        filename="si.pdf",
        markdown="<!-- page: 1 -->\n补充材料",
    )
    content = build_messages("标准", [main_doc, si_doc])[1]["content"]
    assert isinstance(content, list)
    joined = "".join(part["text"] for part in content if part["type"] == "text")
    assert joined.index("主文") < joined.index("补充材料")
    assert sum(1 for part in content if part["type"] == "image_url") == 1


def test_build_messages_injects_batch_context_text_path() -> None:
    """纯文本路径注入批次上下文且位置在审查标准之后、论文文本之前。"""
    doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="<!-- page: 1 -->\n正文",
    )
    messages = build_messages(
        "标准",
        [doc],
        batch_context="## 批次上下文\n本批审查 main.pdf 第 1 页",
    )
    user = messages[1]["content"]
    assert isinstance(user, str)
    assert user.startswith("## 审查标准\n标准\n\n## 批次上下文")
    assert user.index("## 批次上下文") < user.index("## 论文文本")
    assert "本批审查 main.pdf 第 1 页" in user


def test_build_messages_injects_batch_context_vision_path() -> None:
    """视觉路径首个文本部分注入批次上下文。"""
    doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="<!-- page: 1 -->\n正文",
        images=(_page_image(1),),
    )
    messages = build_messages(
        "标准",
        [doc],
        batch_context="## 批次上下文\n本批审查 main.pdf 第 1 页",
    )
    content = messages[1]["content"]
    assert isinstance(content, list)
    first = content[0]
    assert first["type"] == "text"
    assert "## 批次上下文" in first["text"]
    assert first["text"].index("## 批次上下文") < first["text"].index(
        "## 论文文本"
    )
    assert any(part["type"] == "image_url" for part in content)


def test_build_messages_batch_output_reminder_only_for_batches() -> None:
    """批次提示末尾附加顶层 JSON 结构提醒；单次调用不附加。"""
    doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="<!-- page: 1 -->\n正文",
    )
    batched = build_messages("标准", [doc], batch_context="## 批次上下文")
    batched_user = batched[1]["content"]
    assert isinstance(batched_user, str)
    assert "不得嵌套在 verdict 内。结构示例：" in batched_user
    assert batched_user.rstrip().endswith('"limitations": [...]}')
    assert "## 输出提醒" in batched_user
    single = build_messages("标准", [doc])
    assert "## 输出提醒" not in single[1]["content"]
    vision_doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="<!-- page: 1 -->\n正文",
        images=(_page_image(1),),
    )
    vision_batched = build_messages(
        "标准",
        [vision_doc],
        batch_context="## 批次上下文",
    )
    parts = vision_batched[1]["content"]
    assert isinstance(parts, list)
    assert parts[-1]["type"] == "text"
    assert "## 输出提醒" in parts[-1]["text"]
