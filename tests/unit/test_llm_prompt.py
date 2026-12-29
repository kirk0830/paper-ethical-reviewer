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


def test_system_prompt_contains_schema_hints() -> None:
    """系统提示词包含固定 JSON 结构与证据规则要点。"""
    assert "只输出一个 JSON 对象" in SYSTEM_PROMPT
    assert "代码块围栏" in SYSTEM_PROMPT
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
