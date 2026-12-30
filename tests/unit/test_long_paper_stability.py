"""长论文后端稳定性单元测试：解析抢救、恢复链、检查点、缓存与报告。"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from paper_ethical_reviewer import pipeline
from paper_ethical_reviewer.config import AppConfig
from paper_ethical_reviewer.env_overrides import (
    ENV_CACHE_DIR,
    apply_env_overrides,
)
from paper_ethical_reviewer.llm.client import LlmClient, LlmError, LlmUsage
from paper_ethical_reviewer.llm.prompt import PaperDocument
from paper_ethical_reviewer.llm.review import (
    MERGE_SYSTEM_PROMPT,
    AllBatchesFailedError,
    ReviewCancelled,
    ReviewEngine,
    _normalize_nested_batch_result,
    ingest_review_json,
    salvage_review_json,
)
from paper_ethical_reviewer.llm.schema import ReviewResult, Verdict
from paper_ethical_reviewer.pipeline import (
    is_context_limit_error,
    is_vision_rejection,
)
from paper_ethical_reviewer.render import PageImage
from paper_ethical_reviewer.report import render_markdown

_PROMPT = "审查标准"
_BASE_URL = "https://api.example.com/v1"
_API_KEY = "sk-test-secret"


def _issue(title: str, *, severity: str = "major") -> dict[str, Any]:
    """构造一条合法问题字典。

    Args:
        title: 问题标题。
        severity: 严重度。

    Returns:
        问题字典。
    """
    return {
        "category": "data",
        "severity": severity,
        "evidence_grade": "B",
        "title": title,
        "description": "问题描述",
        "evidence": [
            {
                "document": "main.pdf",
                "location": "p.1",
                "quote": "逐字原文",
            }
        ],
        "rationale": "理由",
        "suggestion": "建议",
    }


def _result_json(
    *,
    risk: str = "low",
    summary: str = "结论",
    issues: list[dict[str, Any]] | None = None,
    limitations: list[str] | None = None,
) -> str:
    """构造合法 ReviewResult JSON。

    Args:
        risk: 风险等级。
        summary: 总结。
        issues: 问题列表。
        limitations: 局限列表。

    Returns:
        JSON 字符串。
    """
    return json.dumps(
        {
            "verdict": {"risk_level": risk, "summary": summary},
            "issues": issues or [],
            "limitations": limitations or [],
        },
        ensure_ascii=False,
    )


def _response(
    content: str,
    *,
    finish_reason: str = "stop",
    prompt_tokens: int = 10,
    completion_tokens: int = 5,
) -> httpx.Response:
    """构造成功的 chat 响应。

    Args:
        content: 返回内容。
        finish_reason: 结束原因。
        prompt_tokens: 输入 token。
        completion_tokens: 输出 token。

    Returns:
        httpx.Response。
    """
    return httpx.Response(
        200,
        json={
            "model": "test-model",
            "choices": [
                {
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": finish_reason,
                }
            ],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
            },
        },
    )


def _body(request: httpx.Request) -> dict[str, Any]:
    """解析请求体。

    Args:
        request: HTTP 请求。

    Returns:
        请求体字典。
    """
    return json.loads(request.content.decode("utf-8"))


def _is_merge(body: dict[str, Any]) -> bool:
    """判断请求是否为合并调用。

    Args:
        body: 请求体字典。

    Returns:
        是否合并请求。
    """
    return body["messages"][0]["content"] == MERGE_SYSTEM_PROMPT


def _user_text(body: dict[str, Any]) -> str:
    """拼接 user 消息中的全部文本。

    Args:
        body: 请求体字典。

    Returns:
        文本内容。
    """
    content = body["messages"][1]["content"]
    if isinstance(content, str):
        return content
    return "".join(
        part.get("text", "")
        for part in content
        if isinstance(part, dict) and part.get("type") == "text"
    )


def _page_image(page_no: int) -> PageImage:
    """构造合成页面图像。

    Args:
        page_no: 页码。

    Returns:
        PageImage 实例。
    """
    return PageImage(
        page_no=page_no,
        png_bytes=b"\x89PNG\r\n\x1a\n" + bytes([page_no]),
        width_px=10,
        height_px=10,
        dpi=150,
    )


def _vision_doc(
    pages: int,
    *,
    text: str = "短文本。",
) -> PaperDocument:
    """构造每页含短文本与图像的文档。

    Args:
        pages: 页数。
        text: 每页附加文本。

    Returns:
        PaperDocument 实例。
    """
    markdown = "# 标题\n" + "".join(
        f"<!-- page: {n} -->\n第{n}页{text}\n" for n in range(1, pages + 1)
    )
    images = tuple(_page_image(n) for n in range(1, pages + 1))
    return PaperDocument(
        role="main",
        filename="main.pdf",
        markdown=markdown,
        images=images,
    )


def _text_doc(pages: int, chars: int = 300) -> PaperDocument:
    """构造每页固定字符数的纯文本文档。

    Args:
        pages: 页数。
        chars: 每页正文字符数。

    Returns:
        PaperDocument 实例。
    """
    markdown = "# 文档标题\n" + "".join(
        f"<!-- page: {n} -->\nPAGE-{n}\n" + "甲" * chars + "\n"
        for n in range(1, pages + 1)
    )
    return PaperDocument(role="main", filename="main.pdf", markdown=markdown)


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    model: str = "test-model",
    effort: str = "",
    max_retries: int = 0,
) -> LlmClient:
    """构造带 MockTransport 的客户端。

    Args:
        handler: MockTransport 处理函数。
        model: 模型名。
        effort: 思考强度。
        max_retries: 重试次数。

    Returns:
        LlmClient 实例。
    """
    return LlmClient(
        _BASE_URL,
        _API_KEY,
        model,
        reasoning_effort=effort,
        timeout_s=5.0,
        max_retries=max_retries,
        transport=httpx.MockTransport(handler),
        sleep=lambda _seconds: None,
    )


def _checkpoint_files(directory: Path) -> list[Path]:
    """列出检查点目录内的 JSON 文件。

    Args:
        directory: 检查点目录。

    Returns:
        文件路径列表。
    """
    if not directory.exists():
        return []
    return sorted(directory.glob("*.json"))


def test_finish_length_nonempty_triggers_budget_retry_single() -> None:
    """finish=length 且内容非空截断 → max_tokens=16000 重发且不带坏输出。"""
    truncated = (
        '{"verdict":{"risk_level":"low","summary":"测试"},'
        '"issues":[{"category":"数据'
    )
    valid = _result_json(summary="重发后的结论")
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        bodies.append(body)
        if len(bodies) == 1:
            return _response(truncated, finish_reason="length")
        return _response(valid)

    engine = ReviewEngine(_client(handler))
    doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="<!-- page: 1 -->\n短正文。",
    )
    result, meta = engine.review(_PROMPT, [doc])
    assert result.verdict.summary == "重发后的结论"
    assert meta.mode == "single"
    assert meta.calls == 2
    assert meta.repair_retries == 1
    assert bodies[1]["max_tokens"] == 16000
    assert bodies[1]["messages"] == bodies[0]["messages"]
    serialized = json.dumps(bodies[1]["messages"], ensure_ascii=False)
    assert truncated not in serialized


def test_finish_length_still_after_retry_but_parseable_adds_limitation() -> (
    None
):
    """重发后仍 finish=length 但严格 JSON 可解析时接受并记录限制说明。"""
    valid = _result_json(summary="截断但闭合")
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(_body(request))
        return _response(valid, finish_reason="length")

    engine = ReviewEngine(_client(handler))
    doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="<!-- page: 1 -->\n短正文。",
    )
    result, meta = engine.review(_PROMPT, [doc])
    assert result.verdict.summary == "截断但闭合"
    assert meta.calls == 2
    assert any("长度限制截断" in item for item in result.limitations)


def test_map_reduce_length_retry_uses_16000_and_original_messages() -> None:
    """map-reduce 单批截断重发请求 max_tokens=16000 且不含坏输出。"""
    truncated = '{"verdict":{"risk_level":"low","summary":"测试"},"issues":[{'
    bodies: list[dict[str, Any]] = []
    page1_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal page1_calls
        body = _body(request)
        bodies.append(body)
        if _is_merge(body):
            return _response(_result_json(summary="合并"))
        text = _user_text(body)
        if "第1页" in text:
            page1_calls += 1
            if page1_calls == 1:
                return _response(truncated, finish_reason="length")
            return _response(_result_json(summary="部分一"))
        return _response(_result_json(summary="部分二"))

    engine = ReviewEngine(
        _client(handler),
        max_images_per_request=1,
    )
    engine.review(_PROMPT, [_vision_doc(2)])
    page1_bodies = [
        body
        for body in bodies
        if not _is_merge(body) and "第1页" in _user_text(body)
    ]
    assert len(page1_bodies) == 2
    assert page1_bodies[1]["max_tokens"] == 16000
    assert page1_bodies[1]["messages"] == page1_bodies[0]["messages"]
    assert all(
        message.get("content") != truncated
        for message in page1_bodies[1]["messages"]
    )


def test_retry_still_truncated_splits_and_merges_deterministically(
    tmp_path: Path,
) -> None:
    """重发仍截断 → 二分多页批 → 子批全成功本地合并 → 写顶层检查点。"""
    checkpoint_dir = tmp_path / "review_batches"
    events: list[tuple[str, dict[str, Any]]] = []

    def on_event(name: str, fields: dict[str, Any]) -> None:
        events.append((name, fields))

    bodies: list[dict[str, Any]] = []
    batch1_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal batch1_calls
        body = _body(request)
        bodies.append(body)
        if _is_merge(body):
            return _response(_result_json(summary="总合并", issues=[]))
        text = _user_text(body)
        if "PAGE-1" in text and "PAGE-2" in text:
            batch1_calls += 1
            return _response("截断内容", finish_reason="length")
        if "PAGE-1" in text:
            return _response(
                _result_json(summary="页1", issues=[_issue("页1问题")])
            )
        if "PAGE-2" in text:
            return _response(
                _result_json(summary="页2", issues=[_issue("页2问题")])
            )
        return _response(
            _result_json(summary="批2", issues=[_issue("页3问题")])
        )

    engine = ReviewEngine(
        _client(handler),
        context_window=1500,
        output_reserve_tokens=100,
        checkpoint_dir=checkpoint_dir,
        on_event=on_event,
    )
    result, meta = engine.review(_PROMPT, [_text_doc(4)])
    assert result.verdict.summary == "总合并"
    assert meta.mode == "map-reduce"
    assert meta.planned_batches == 2
    assert meta.completed_batches == 2
    assert meta.partial is False
    assert batch1_calls == 2
    batches = [fields for name, fields in events if name == "batch_finished"]
    assert [item["index"] for item in batches] == [1, 2]
    assert all(item["status"] == "ok" for item in batches)
    assert batches[0]["issues"] == 2
    phases = [
        fields["phase"] for name, fields in events if name == "batch_progress"
    ]
    assert "retry" in phases
    assert "split" in phases
    assert "sub_batch" in phases
    sub_requests = [
        _user_text(body)
        for body in bodies
        if not _is_merge(body)
        and "PAGE-1" in _user_text(body)
        and "PAGE-2" not in _user_text(body)
    ]
    assert len(sub_requests) == 1
    files = _checkpoint_files(checkpoint_dir)
    assert len(files) == 2


def test_split_vision_chunk_distributes_images_per_page() -> None:
    """含图多页批按页锚点二分时图像随页归属到对应子批。"""
    doc = _vision_doc(2)
    engine = ReviewEngine(_client(lambda request: _response("{}")))
    sub_chunks = engine._split_chunks(doc, 0)
    assert sub_chunks is not None
    assert len(sub_chunks) == 2
    assert [image.page_no for image in sub_chunks[0].images] == [1]
    assert [image.page_no for image in sub_chunks[1].images] == [2]
    assert "<!-- page: 1 -->" in sub_chunks[0].markdown
    assert "<!-- page: 2 -->" in sub_chunks[1].markdown


def test_salvage_review_json_keeps_valid_and_counts_discarded() -> None:
    """使用 partialjson 抢救：保留 2 条合法问题、丢弃 1 条残缺条目。"""
    content = (
        '{"verdict":{"risk_level":"low","summary":"测试"},'
        '"issues":['
        + json.dumps(_issue("问题一"), ensure_ascii=False)
        + ","
        + json.dumps(
            _issue("问题二", severity="critical"),
            ensure_ascii=False,
        )
        + ',{"category":"数据","severity":"cri'
    )
    salvaged = salvage_review_json(content)
    assert salvaged is not None
    result, discarded = salvaged
    assert [issue.title for issue in result.issues] == ["问题一", "问题二"]
    assert discarded == 1
    assert any(
        "保留 2 条完整问题、丢弃 1 条" in item for item in result.limitations
    )
    assert any(
        item.startswith("模型输出未完整闭合") for item in result.limitations
    )
    assert result.verdict.risk_level == "low"


def test_salvage_review_json_rejects_truncated_verdict_with_broken_issues() -> (
    None
):
    """总结半截且 issues 全残缺时不判成 none 空报告而判失败。"""
    content = (
        '{"verdict":{"risk_level":"none","summary":"半截总结",'
        '"issues":[{"category":"数据","severity":"cri'
    )
    assert salvage_review_json(content) is None
    variant = (
        '{"verdict":{"risk_level":"low","summary":"半截总结"},'
        '"issues":[{"category":"数据","severity":"cri'
    )
    assert salvage_review_json(variant) is None


def test_salvage_review_json_synthesizes_verdict_from_issues() -> None:
    """结论不合法时按最高严重度合成并写入固定诚实说明。"""
    content = (
        '{"verdict":{"risk_level":"bad","summary":"x"},"issues":['
        + json.dumps(_issue("小问题", severity="minor"), ensure_ascii=False)
        + "]}"
    )
    salvaged = salvage_review_json(content)
    assert salvaged is not None
    result, discarded = salvaged
    assert discarded == 0
    assert result.verdict.risk_level == "low"
    assert result.verdict.summary == (
        "模型输出未完整生成，以下为截断抢救保留的问题条目。"
    )


def test_map_reduce_salvage_does_not_write_checkpoint(tmp_path: Path) -> None:
    """二分到最小单元后截断 → 抢救成功、不写该批检查点。"""
    checkpoint_dir = tmp_path / "review_batches"
    events: list[tuple[str, dict[str, Any]]] = []
    salvaged_content = (
        '{"verdict":{"risk_level":"low","summary":"测试"},"issues":['
        + json.dumps(_issue("问题一"), ensure_ascii=False)
        + ","
        + json.dumps(_issue("问题二", severity="minor"), ensure_ascii=False)
        + ',{"category":"数据","severity":"cri'
    )
    merge_bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            merge_bodies.append(body)
            return _response(_result_json(summary="合并"))
        if "第1页" in _user_text(body):
            return _response(salvaged_content, finish_reason="length")
        return _response(_result_json(summary="部分二"))

    engine = ReviewEngine(
        _client(handler),
        max_images_per_request=1,
        checkpoint_dir=checkpoint_dir,
        on_event=lambda name, fields: events.append((name, fields)),
    )
    result, meta = engine.review(_PROMPT, [_vision_doc(2)])
    assert result.verdict.summary == "合并"
    assert meta.salvaged_batches == 1
    assert meta.salvage_causes == ("length",)
    assert meta.partial is False
    statuses = {
        fields["index"]: fields["status"]
        for name, fields in events
        if name == "batch_finished"
    }
    assert statuses == {1: "salvaged", 2: "ok"}
    finished = {
        fields["index"]: fields
        for name, fields in events
        if name == "batch_finished"
    }
    assert finished[1]["salvage_cause"] == "length"
    assert "salvage_cause" not in finished[2]
    salvage_events = [
        fields
        for name, fields in events
        if name == "batch_progress" and fields.get("phase") == "salvage"
    ]
    assert salvage_events
    assert salvage_events[0]["salvage_cause"] == "length"
    assert "保留 2 条完整问题、丢弃 1 条" in salvage_events[0]["detail"]
    merge_user = merge_bodies[0]["messages"][1]["content"]
    assert "模型输出未完整闭合" in merge_user
    files = _checkpoint_files(checkpoint_dir)
    assert len(files) == 1
    stored = json.loads(files[0].read_text(encoding="utf-8"))
    assert stored["result"]["issues"] == []


def test_nested_up_shift_clean_parse_without_salvage(tmp_path: Path) -> None:
    """嵌套 issues/limitations 在 verdict 内、顶层缺失时无损上移不抢救。"""
    checkpoint_dir = tmp_path / "review_batches"
    events: list[tuple[str, dict[str, Any]]] = []
    merged_limitations: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            merged_limitations.append(body["messages"][1]["content"])
            return _response(_result_json(summary="合并"))
        content = json.dumps(
            {
                "verdict": {
                    "risk_level": "low",
                    "summary": "部分",
                    "limitations": ["批内局限"],
                },
                "issues": [_issue("嵌套问题")],
            },
            ensure_ascii=False,
        )
        return _response(content)

    engine = ReviewEngine(
        _client(handler),
        max_images_per_request=1,
        checkpoint_dir=checkpoint_dir,
        on_event=lambda name, fields: events.append((name, fields)),
    )
    _, meta = engine.review(_PROMPT, [_vision_doc(2)])
    assert meta.repair_retries == 0
    assert meta.salvaged_batches == 0
    assert meta.salvage_causes == ()
    assert not any(name == "batch_progress" for name, _ in events)
    assert meta.calls == 3
    assert "模型输出未完整闭合" not in merged_limitations[0]
    assert len(_checkpoint_files(checkpoint_dir)) == 2


def test_normalize_nested_helper_variants() -> None:
    """嵌套上移仅处理可无损补齐结构，歧义或多余字段返回 None。"""
    base_verdict = {
        "risk_level": "low",
        "summary": "s",
        "issues": [],
        "limitations": ["l"],
    }
    full_nested = json.dumps({"verdict": base_verdict})
    assert _normalize_nested_batch_result(full_nested) is not None
    partial_top = json.dumps(
        {
            "verdict": {
                "risk_level": "low",
                "summary": "s",
                "limitations": ["l"],
            },
            "issues": [],
        }
    )
    normalized = _normalize_nested_batch_result(partial_top)
    assert normalized is not None
    assert json.loads(normalized)["limitations"] == ["l"]
    ambiguous = json.dumps({"verdict": base_verdict, "issues": []})
    assert _normalize_nested_batch_result(ambiguous) is None
    extra = json.dumps({"verdict": {**base_verdict, "extra": 1}})
    assert _normalize_nested_batch_result(extra) is None


def test_context_limit_error_splits_instead_of_vision_fallback() -> None:
    """400 上下文超长归因输入过大并走降批二分，而非拒图。"""
    error = LlmError("context length exceeded", status_code=400)
    assert is_context_limit_error(error) is True
    assert is_vision_rejection(error) is False
    assert is_vision_rejection(
        LlmError("image_url unsupported", status_code=400)
    )
    assert is_vision_rejection(LlmError("payload too large", status_code=413))

    events: list[tuple[str, dict[str, Any]]] = []
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        bodies.append(body)
        if _is_merge(body):
            return _response(_result_json(summary="合并"))
        text = _user_text(body)
        if "PAGE-1" in text and "PAGE-2" in text:
            return httpx.Response(
                400,
                json={"error": {"message": "maximum context length exceeded"}},
            )
        if "PAGE-1" in text:
            return _response(_result_json(summary="页1"))
        return _response(_result_json(summary="页2"))

    engine = ReviewEngine(
        _client(handler),
        context_window=1500,
        output_reserve_tokens=100,
        on_event=lambda name, fields: events.append((name, fields)),
    )
    result, meta = engine.review(_PROMPT, [_text_doc(4)])
    assert result.verdict.summary == "合并"
    assert meta.planned_batches == 2
    assert meta.completed_batches == 2
    assert meta.partial is False
    split_events = [
        fields
        for name, fields in events
        if name == "batch_progress" and fields.get("phase") == "split"
    ]
    assert split_events
    chunk_calls = [body for body in bodies if not _is_merge(body)]
    assert len(chunk_calls) == 6
    assert any("PAGE-3" in _user_text(body) for body in chunk_calls)


def test_merge_llm_error_falls_back_to_deterministic() -> None:
    """合并调用抛 LlmError 时回退确定性合并并写告警到 limitations。"""
    events: list[tuple[str, dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            return httpx.Response(500, json={"error": "down"})
        if "第1页" in _user_text(body):
            return _response(
                _result_json(summary="部分一", issues=[_issue("问题一")])
            )
        return _response(
            _result_json(summary="部分二", issues=[_issue("问题二")])
        )

    engine = ReviewEngine(
        _client(handler),
        max_images_per_request=1,
        on_event=lambda name, fields: events.append((name, fields)),
    )
    result, meta = engine.review(_PROMPT, [_vision_doc(2)])
    assert [issue.title for issue in result.issues] == ["问题一", "问题二"]
    assert any("兜底" in warning for warning in meta.warnings)
    assert any("兜底" in item for item in result.limitations)
    merge_finished = [
        fields for name, fields in events if name == "merge_finished"
    ]
    assert merge_finished[0]["fallback"] is True


def test_merge_token_budget_uses_deterministic_merge() -> None:
    """合并输入超出预算 60% 时不调 LLM，直接确定性合并并写说明。"""
    bodies: list[dict[str, Any]] = []
    long_summary = "结论" * 400

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        bodies.append(body)
        if _is_merge(body):
            raise AssertionError("超预算时不应调用 LLM 合并")
        return _response(_result_json(summary=long_summary))

    engine = ReviewEngine(
        _client(handler),
        context_window=1500,
        output_reserve_tokens=100,
        max_images_per_request=1,
    )
    result, meta = engine.review(_PROMPT, [_vision_doc(2)])
    assert meta.mode == "map-reduce"
    assert any("合并输入超出预算" in item for item in result.limitations)
    assert all(not _is_merge(body) for body in bodies)


def test_checkpoint_resume_caches_successful_batches(tmp_path: Path) -> None:
    """第二轮重跑命中第 1/3 批检查点，仅重跑失败批与合并。"""
    checkpoint_dir = tmp_path / "review_batches"
    docs = [_vision_doc(3)]

    def handler_first(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            return _response(_result_json(summary="首轮合并"))
        if "第2页" in _user_text(body):
            return httpx.Response(500, json={"error": "down"})
        return _response(_result_json(summary="部分", issues=[_issue("问题")]))

    engine_first = ReviewEngine(
        _client(handler_first),
        max_images_per_request=1,
        checkpoint_dir=checkpoint_dir,
    )
    _, meta_first = engine_first.review(_PROMPT, docs)
    assert meta_first.partial is True
    assert [item["index"] for item in meta_first.failed_batches] == [2]
    assert meta_first.failed_batches[0]["pages"] == [2]
    assert meta_first.cache_hits == 0
    assert len(_checkpoint_files(checkpoint_dir)) == 2

    events_second: list[tuple[str, dict[str, Any]]] = []
    bodies_second: list[dict[str, Any]] = []

    def handler_second(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        bodies_second.append(body)
        if _is_merge(body):
            return _response(_result_json(summary="二次合并"))
        return _response(_result_json(summary="补跑批2"))

    engine_second = ReviewEngine(
        _client(handler_second),
        max_images_per_request=1,
        checkpoint_dir=checkpoint_dir,
        on_event=lambda name, fields: events_second.append((name, fields)),
    )
    _, meta_second = engine_second.review(_PROMPT, docs)
    assert meta_second.partial is False
    assert meta_second.planned_batches == 3
    assert meta_second.completed_batches == 3
    assert meta_second.cache_hits == 2
    assert meta_second.cached_tokens == 30
    assert meta_second.usage.prompt_tokens == 20
    assert meta_second.usage.completion_tokens == 10
    assert len(bodies_second) == 2
    assert _is_merge(bodies_second[0]) is False
    assert "第2页" in _user_text(bodies_second[0])
    assert sum(1 for body in bodies_second if _is_merge(body)) == 1
    statuses = [
        fields for name, fields in events_second if name == "batch_finished"
    ]
    assert [item["status"] for item in statuses] == [
        "cached",
        "ok",
        "cached",
    ]
    starts = [
        fields for name, fields in events_second if name == "batch_started"
    ]
    assert [item["cached_hint"] for item in starts] == [True, False, True]


def test_no_cache_skips_checkpoint_read_and_write(tmp_path: Path) -> None:
    """no_cache=True 时既不读也不写批次检查点。"""
    checkpoint_dir = tmp_path / "review_batches"
    handler = lambda request: (  # noqa: E731
        _response(_result_json(summary="合并"))
        if _is_merge(_body(request))
        else _response(_result_json(summary="部分"))
    )
    engine_write = ReviewEngine(
        _client(handler),
        max_images_per_request=1,
        checkpoint_dir=checkpoint_dir,
    )
    engine_write.review(_PROMPT, [_vision_doc(2)])
    assert len(_checkpoint_files(checkpoint_dir)) == 2

    bodies: list[dict[str, Any]] = []

    def counting_handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        bodies.append(body)
        if _is_merge(body):
            return _response(_result_json(summary="合并"))
        return _response(_result_json(summary="部分"))

    engine_no_cache = ReviewEngine(
        _client(counting_handler),
        max_images_per_request=1,
        checkpoint_dir=checkpoint_dir,
        no_cache=True,
    )
    _, meta = engine_no_cache.review(_PROMPT, [_vision_doc(2)])
    assert meta.cache_hits == 0
    assert len(bodies) == 3
    assert len(_checkpoint_files(checkpoint_dir)) == 2

    fresh_dir = tmp_path / "fresh"
    engine_fresh = ReviewEngine(
        _client(counting_handler),
        max_images_per_request=1,
        checkpoint_dir=fresh_dir,
        no_cache=True,
    )
    engine_fresh.review(_PROMPT, [_vision_doc(2)])
    assert _checkpoint_files(fresh_dir) == []


def test_checkpoint_key_changes_with_model_or_prompt(tmp_path: Path) -> None:
    """修改模型或提示词后 key 变化，不复用旧检查点。"""
    checkpoint_dir = tmp_path / "review_batches"
    handler = lambda request: (  # noqa: E731
        _response(_result_json(summary="合并"))
        if _is_merge(_body(request))
        else _response(_result_json(summary="部分"))
    )
    first = ReviewEngine(
        _client(handler, model="model-a"),
        max_images_per_request=1,
        checkpoint_dir=checkpoint_dir,
    )
    first.review(_PROMPT, [_vision_doc(2)])
    assert len(_checkpoint_files(checkpoint_dir)) == 2

    calls: list[dict[str, Any]] = []

    def counting_handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        calls.append(body)
        if _is_merge(body):
            return _response(_result_json(summary="合并"))
        return _response(_result_json(summary="部分"))

    other_model = ReviewEngine(
        _client(counting_handler, model="model-b"),
        max_images_per_request=1,
        checkpoint_dir=checkpoint_dir,
    )
    _, meta_model = other_model.review(_PROMPT, [_vision_doc(2)])
    assert meta_model.cache_hits == 0
    assert len(calls) == 3

    calls.clear()
    other_prompt = ReviewEngine(
        _client(counting_handler, model="model-a"),
        max_images_per_request=1,
        checkpoint_dir=checkpoint_dir,
    )
    _, meta_prompt = other_prompt.review("另一套审查标准", [_vision_doc(2)])
    assert meta_prompt.cache_hits == 0
    assert len(calls) == 3


def test_checkpoint_file_contains_no_api_key_and_bad_file_ignored(
    tmp_path: Path,
) -> None:
    """检查点文件不含 api_key；损坏检查点按 miss 处理不崩溃。"""
    checkpoint_dir = tmp_path / "review_batches"
    handler = lambda request: (  # noqa: E731
        _response(_result_json(summary="合并"))
        if _is_merge(_body(request))
        else _response(_result_json(summary="部分"))
    )
    engine = ReviewEngine(
        _client(handler),
        max_images_per_request=1,
        checkpoint_dir=checkpoint_dir,
    )
    engine.review(_PROMPT, [_vision_doc(2)])
    files = _checkpoint_files(checkpoint_dir)
    assert len(files) == 2
    for path in files:
        raw = path.read_text(encoding="utf-8")
        assert _API_KEY not in raw
        assert "api_key" not in raw
    for path in files:
        path.write_text("{not json", encoding="utf-8")
    calls: list[dict[str, Any]] = []

    def counting_handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        calls.append(body)
        if _is_merge(body):
            return _response(_result_json(summary="新合并"))
        return _response(_result_json(summary="新部分"))

    second = ReviewEngine(
        _client(counting_handler),
        max_images_per_request=1,
        checkpoint_dir=checkpoint_dir,
    )
    _, meta = second.review(_PROMPT, [_vision_doc(2)])
    assert meta.cache_hits == 0
    assert len(calls) == 3


def test_lru_cleanup_removes_oldest_by_mtime(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """超过容量上限时按 mtime 最旧优先删除检查点。"""
    checkpoint_dir = tmp_path / "review_batches"
    checkpoint_dir.mkdir(parents=True)
    payload = "x" * 600
    paths = []
    for index, age in enumerate((300, 200, 100)):
        path = checkpoint_dir / f"k{index}.json"
        path.write_text(payload, encoding="utf-8")
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))
        paths.append(path)
    from paper_ethical_reviewer.llm import review as review_module

    monkeypatch.setattr(review_module, "MAX_CHECKPOINT_BYTES", 1300)
    engine = ReviewEngine(
        _client(lambda request: _response("{}")),
        checkpoint_dir=checkpoint_dir,
    )
    engine._cleanup_checkpoints(checkpoint_dir)
    assert not paths[0].exists()
    assert paths[1].exists()
    assert paths[2].exists()


def test_checkpoint_hit_refreshes_mtime(tmp_path: Path) -> None:
    """检查点命中时刷新 mtime 实现 LRU。"""
    checkpoint_dir = tmp_path / "review_batches"
    checkpoint_dir.mkdir(parents=True)
    engine = ReviewEngine(
        _client(lambda request: _response("{}")),
        max_images_per_request=1,
        checkpoint_dir=checkpoint_dir,
    )
    doc = _vision_doc(1)
    key = engine._checkpoint_key(_PROMPT, doc, "")
    result = ReviewResult(
        verdict=Verdict(risk_level="low", summary="s"),
        issues=[],
        limitations=[],
    )
    engine._store_checkpoint(
        key,
        result,
        usage=LlmUsage(prompt_tokens=3, completion_tokens=2),
        raw_outputs=("raw",),
        calls=1,
    )
    path = checkpoint_dir / f"{key}.json"
    old = time.time() - 10000
    os.utime(path, (old, old))
    loaded = engine._load_checkpoint(key)
    assert loaded is not None
    assert loaded[1].prompt_tokens == 3
    assert path.stat().st_mtime > old


def test_vision_multi_page_batch_splits_into_image_sub_batches() -> None:
    """含图多页批截断后二分为带图子批，子批成功本地合并且结果干净。"""
    from paper_ethical_reviewer.llm.review import _RunState

    events: list[tuple[str, dict[str, Any]]] = []
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        bodies.append(body)
        content = body["messages"][1]["content"]
        images = [
            part
            for part in content
            if isinstance(part, dict) and part.get("type") == "image_url"
        ]
        if len(images) == 2:
            return _response("截断", finish_reason="length")
        if len(images) != 1:
            return _response(_result_json(summary="合并"))
        text = _user_text(body)
        if "第1页" in text:
            return _response(
                _result_json(summary="页1", issues=[_issue("页1问题")])
            )
        return _response(
            _result_json(summary="页2", issues=[_issue("页2问题")])
        )

    engine = ReviewEngine(
        _client(handler),
        checkpoint_dir=None,
        on_event=lambda name, fields: events.append((name, fields)),
    )
    state = _RunState()
    outcome = engine._run_unit(
        _PROMPT,
        _vision_doc(2),
        index=1,
        total=1,
        batch_context="批次上下文",
        depth=0,
        state=state,
    )
    assert outcome.result is not None
    assert outcome.clean is True
    assert [issue.title for issue in outcome.result.issues] == [
        "页1问题",
        "页2问题",
    ]
    assert len(bodies) == 4
    assert [
        sum(
            1
            for part in body["messages"][1]["content"]
            if isinstance(part, dict) and part.get("type") == "image_url"
        )
        for body in bodies
    ] == [2, 2, 1, 1]
    phases = [
        fields.get("phase")
        for name, fields in events
        if name == "batch_progress"
    ]
    assert "split" in phases


def test_all_batches_failed_error_carries_raw_outputs() -> None:
    """全部顶层批失败时抛出 AllBatchesFailedError 并携带 raw_outputs。"""
    bad = (
        '{"verdict":{"risk_level":"low","summary":"x"},'
        '"issues":[{"category":"数据","severity":"cri'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            return _response(_result_json(summary="不应调用"))
        return _response(bad)

    engine = ReviewEngine(
        _client(handler),
        max_images_per_request=1,
    )
    with pytest.raises(AllBatchesFailedError) as excinfo:
        engine.review(_PROMPT, [_vision_doc(2)])
    error = excinfo.value
    assert len(error.raw_outputs) == 4
    assert len(error.failed_batches) == 2
    assert error.usage.completion_tokens > 0
    assert error.duration_s >= 0


def test_engine_cancel_callback_raises_review_cancelled() -> None:
    """should_cancel 返回 True 时在批次边界抛出 ReviewCancelled。"""
    engine = ReviewEngine(
        _client(lambda request: _response(_result_json())),
        max_images_per_request=1,
        should_cancel=lambda: True,
    )
    with pytest.raises(ReviewCancelled):
        engine.review(_PROMPT, [_vision_doc(2)])


def test_env_overrides_cache_dir() -> None:
    """PAPER_REVIEW_CACHE 非空覆盖 paths.cache_dir，空值保留原值。"""
    cfg = AppConfig(paths={"cache_dir": "cfg-cache"})
    updated = apply_env_overrides(cfg, {ENV_CACHE_DIR: "  env-cache  "})
    assert updated.paths.cache_dir == "env-cache"
    assert cfg.paths.cache_dir == "cfg-cache"
    blank = apply_env_overrides(cfg, {ENV_CACHE_DIR: "   "})
    assert blank.paths.cache_dir == "cfg-cache"


def test_build_cloud_extractors_memory_overrides_priority(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """内存 overrides 优先于环境变量与凭据管理器。"""
    for name in (
        "PAPER_REVIEW_OCR_MINERU_TOKEN",
        "PAPER_REVIEW_OCR_PADDLEOCR_API_KEY",
        "PAPER_REVIEW_OCR_PADDLEOCR_URL",
        "PAPER_REVIEW_OCR_PADDLEOCR_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)

    def fail_secret(name: str) -> str | None:
        raise AssertionError(name)

    monkeypatch.setattr(pipeline, "get_secret", fail_secret)
    extractors = pipeline.build_cloud_extractors(
        AppConfig(),
        overrides={
            "mineru_token": "mem-mineru",
            "paddleocr_api_key": "mem-paddle",
            "paddleocr_url": "https://paddle.example/jobs",
            "paddleocr_model": "PaddleOCR-Mem",
        },
    )
    assert set(extractors) == {"mineru", "paddleocr"}
    assert (
        extractors["mineru"]._headers()["Authorization"] == "Bearer mem-mineru"
    )
    paddle = extractors["paddleocr"]
    assert paddle._headers()["Authorization"] == "Bearer mem-paddle"
    assert paddle._jobs_url() == "https://paddle.example/jobs"
    assert paddle._model == "PaddleOCR-Mem"


def test_apply_certificate_config_maps_fields_and_skips_blanks() -> None:
    """证书非空字段映射到配置与 overrides，空/非法值不覆盖。"""
    cfg = AppConfig(
        llm={
            "base_url": "https://orig.example/v1",
            "model": "orig-model",
            "reasoning_effort": "low",
            "context_window": 128000,
        },
        ocr={
            "mode": "local",
            "cloud_provider": "paddleocr",
            "fallback_provider": "mineru",
        },
    )
    payload = {
        "schema": 1,
        "llm": {
            "base_url": "",
            "api_key": "sk-cert-fake-123",
            "models": [],
            "selected_model": "cert-model",
            "selected_effort": "",
            "selected_context_window": "400K",
        },
        "ocr": {
            "mode": "always",
            "cloud_provider": "mineru",
            "fallback_provider": "",
            "mineru": {"token": "cert-mineru"},
            "paddleocr": {
                "api_key": "cert-paddle",
                "url": "https://paddle.example/jobs",
                "model": "PaddleOCR-Cert",
            },
        },
    }
    updated, overrides = pipeline.apply_certificate_config(cfg, payload)
    assert updated.llm.base_url == "https://orig.example/v1"
    assert updated.llm.model == "cert-model"
    assert updated.llm.reasoning_effort == "low"
    assert updated.llm.context_window == 400000
    assert updated.ocr.mode == "always"
    assert updated.ocr.cloud_provider == "mineru"
    assert updated.ocr.fallback_provider == "mineru"
    assert overrides["api_key"] == "sk-cert-fake-123"
    assert overrides["ocr_credentials"] == {
        "mineru_token": "cert-mineru",
        "paddleocr_api_key": "cert-paddle",
        "paddleocr_url": "https://paddle.example/jobs",
        "paddleocr_model": "PaddleOCR-Cert",
    }
    assert pipeline._parse_context_window_label("200K") == 200000
    assert pipeline._parse_context_window_label("1M") == 1000000
    assert pipeline._parse_context_window_label("128000") == 128000
    assert pipeline._parse_context_window_label("abc") is None


def test_render_markdown_partial_warning_and_failed_batches() -> None:
    """report.md 在 run.partial 时渲染顶部警示块与失败批次详情。"""
    report = {
        "schema_version": "1.1",
        "paper": {"id": "pid", "documents": []},
        "verdict": {"risk_level": "low", "summary": "部分"},
        "issues": [],
        "limitations": ["部分批次审查失败"],
        "run": {
            "model": "m",
            "mode": "map-reduce",
            "partial": True,
            "extraction": [],
            "map_reduce": {
                "planned_batches": 2,
                "completed_batches": 1,
                "cache_hits": 0,
                "cached_tokens": 0,
                "salvaged_batches": 0,
                "failed_batches": [
                    {
                        "index": 2,
                        "document": "main.pdf",
                        "pages": [9, 10],
                        "reason": "HTTP 500",
                    }
                ],
            },
        },
    }
    markdown = render_markdown(report)
    assert markdown.splitlines()[0].startswith("# 伦理审查报告")
    assert (
        "> ⚠️ 部分审查报告：本次审查有部分批次失败，部分页未纳入覆盖，"
        "结果存在遗漏风险。"
    ) in markdown
    assert markdown.index("⚠️") < markdown.index("## 结论")
    assert "第 2 批（main.pdf，页 9、10）：HTTP 500" in markdown
    assert "部分审查（partial）：是" in markdown


def test_length_retry_empty_content_splits_instead_of_failing() -> None:
    """加大预算重发返回空正文 length → 触发二分，不直接整批失败。"""
    events: list[tuple[str, dict[str, Any]]] = []
    bodies: list[dict[str, Any]] = []
    merge_payloads: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        bodies.append(body)
        if _is_merge(body):
            merge_payloads.append(body["messages"][1]["content"])
            return _response(_result_json(summary="总合并"))
        text = _user_text(body)
        if "PAGE-1" in text and "PAGE-2" in text:
            if body.get("max_tokens") == 16000:
                return _response("", finish_reason="length")
            return _response("首次截断", finish_reason="length")
        if "PAGE-1" in text:
            return _response(
                _result_json(summary="页1", issues=[_issue("页1问题")])
            )
        if "PAGE-2" in text:
            return _response(
                _result_json(summary="页2", issues=[_issue("页2问题")])
            )
        return _response(_result_json(summary="批2"))

    engine = ReviewEngine(
        _client(handler),
        context_window=1500,
        output_reserve_tokens=100,
        on_event=lambda name, fields: events.append((name, fields)),
    )
    result, meta = engine.review(_PROMPT, [_text_doc(4)])
    assert result.verdict.summary == "总合并"
    assert meta.planned_batches == 2
    assert meta.completed_batches == 2
    assert meta.partial is False
    batch1_bodies = [
        body
        for body in bodies
        if not _is_merge(body)
        and "PAGE-1" in _user_text(body)
        and "PAGE-2" in _user_text(body)
    ]
    assert len(batch1_bodies) == 2
    assert batch1_bodies[1]["max_tokens"] == 16000
    assert batch1_bodies[1]["messages"] == batch1_bodies[0]["messages"]
    phases = [
        fields.get("phase")
        for name, fields in events
        if name == "batch_progress"
    ]
    assert "split" in phases
    assert merge_payloads and "页1问题" in merge_payloads[0]
    assert "页2问题" in merge_payloads[0]


def test_first_call_length_exhausted_goes_to_budget_retry() -> None:
    """首次调用抛 LlmLengthExhaustedError → 仍走 max_tokens=16000 重发。"""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        bodies.append(body)
        if _is_merge(body):
            return _response(_result_json(summary="合并"))
        if "第1页" in _user_text(body):
            if body.get("max_tokens") == 16000:
                return _response(
                    _result_json(summary="批1", issues=[_issue("问题1")])
                )
            return _response("", finish_reason="length")
        return _response(_result_json(summary="批2"))

    engine = ReviewEngine(
        _client(handler),
        max_images_per_request=1,
    )
    result, meta = engine.review(_PROMPT, [_vision_doc(2)])
    assert result.verdict.summary == "合并"
    assert meta.completed_batches == 2
    assert meta.partial is False
    assert meta.repair_retries == 1
    batch1_bodies = [
        body
        for body in bodies
        if not _is_merge(body) and "第1页" in _user_text(body)
    ]
    assert [body.get("max_tokens") for body in batch1_bodies] == [
        None,
        6000,
        16000,
    ]
    assert batch1_bodies[2]["messages"] == batch1_bodies[0]["messages"]


def test_length_retry_exhausted_single_page_salvages_first_content() -> None:
    """空正文 length 重发遇最小单元不可二分 → 抢救首次半截合法问题。"""
    from paper_ethical_reviewer.llm.review import _RunState

    truncated = (
        '{"verdict":{"risk_level":"low","summary":"测试"},"issues":['
        + json.dumps(_issue("问题一"), ensure_ascii=False)
        + ","
        + json.dumps(_issue("问题二", severity="minor"), ensure_ascii=False)
        + ',{"category":"数据","severity":"cri'
    )
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        bodies.append(body)
        if body.get("max_tokens") == 16000:
            return _response("", finish_reason="length")
        return _response(truncated, finish_reason="length")

    engine = ReviewEngine(_client(handler))
    doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="<!-- page: 1 -->\n短正文。",
    )
    outcome = engine._run_unit(
        _PROMPT,
        doc,
        index=1,
        total=1,
        batch_context="批次上下文",
        depth=0,
        state=_RunState(),
    )
    assert outcome.result is not None
    assert [issue.title for issue in outcome.result.issues] == [
        "问题一",
        "问题二",
    ]
    assert outcome.salvaged is True
    assert outcome.clean is False
    assert len(bodies) == 2
    assert bodies[1]["max_tokens"] == 16000


def test_budget_retry_network_error_salvages_first_content(
    tmp_path: Path,
) -> None:
    """重发遇普通 503 耗尽 → 抢救首次半截问题、标 salvaged 且不写检查点。"""
    checkpoint_dir = tmp_path / "review_batches"
    events: list[tuple[str, dict[str, Any]]] = []
    merge_payloads: list[str] = []
    truncated = (
        '{"verdict":{"risk_level":"low","summary":"测试"},"issues":['
        + json.dumps(_issue("问题一"), ensure_ascii=False)
        + ","
        + json.dumps(_issue("问题二", severity="minor"), ensure_ascii=False)
        + ',{"category":"数据","severity":"cri'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            merge_payloads.append(body["messages"][1]["content"])
            return _response(_result_json(summary="合并"))
        if "第1页" in _user_text(body):
            if body.get("max_tokens") == 16000:
                return httpx.Response(503, json={"error": "down"})
            return _response(truncated, finish_reason="length")
        return _response(
            _result_json(summary="批2", issues=[_issue("三号问题")])
        )

    engine = ReviewEngine(
        _client(handler),
        max_images_per_request=1,
        checkpoint_dir=checkpoint_dir,
        on_event=lambda name, fields: events.append((name, fields)),
    )
    result, meta = engine.review(_PROMPT, [_vision_doc(2)])
    assert result.verdict.summary == "合并"
    assert meta.partial is False
    assert meta.salvaged_batches == 1
    assert meta.salvage_causes == ("length",)
    statuses = [
        fields["status"] for name, fields in events if name == "batch_finished"
    ]
    assert statuses == ["salvaged", "ok"]
    phases = [
        fields.get("phase")
        for name, fields in events
        if name == "batch_progress"
    ]
    assert "salvage" in phases
    assert "split" not in phases
    salvage_events = [
        fields
        for name, fields in events
        if name == "batch_progress" and fields.get("phase") == "salvage"
    ]
    assert salvage_events[0]["salvage_cause"] == "length"
    assert "保留 2 条完整问题、丢弃 1 条" in salvage_events[0]["detail"]
    assert merge_payloads
    assert "问题一" in merge_payloads[0]
    assert "问题二" in merge_payloads[0]
    files = _checkpoint_files(checkpoint_dir)
    assert len(files) == 1


def test_split_partial_loss_marks_batch_failed_not_salvaged(
    tmp_path: Path,
) -> None:
    """二分后子批彻底失败 → 顶层批标 failed、不误增 salvaged_batches。"""
    checkpoint_dir = tmp_path / "review_batches"
    events: list[tuple[str, dict[str, Any]]] = []
    merge_payloads: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            merge_payloads.append(body["messages"][1]["content"])
            return _response(_result_json(summary="合并"))
        content = body["messages"][1]["content"]
        images = [
            part
            for part in content
            if isinstance(part, dict) and part.get("type") == "image_url"
        ]
        if len(images) == 2:
            return _response("截断内容", finish_reason="length")
        if len(images) == 1:
            if "第1页" in _user_text(body):
                return _response(
                    _result_json(summary="页1", issues=[_issue("页1问题")])
                )
            return httpx.Response(500, json={"error": "down"})
        return _response(
            _result_json(summary="文本批", issues=[_issue("文本问题")])
        )

    engine = ReviewEngine(
        _client(handler),
        context_window=5000,
        output_reserve_tokens=100,
        max_images_per_request=2,
        checkpoint_dir=checkpoint_dir,
        on_event=lambda name, fields: events.append((name, fields)),
    )
    result, meta = engine.review(
        _PROMPT,
        [_vision_doc(2), _text_doc(2, chars=1500)],
    )
    assert result.verdict.summary == "合并"
    assert meta.planned_batches == 2
    assert meta.completed_batches == 2
    assert meta.partial is True
    assert meta.salvaged_batches == 0
    assert any(
        item["index"] == 1 and item["pages"] == [2]
        for item in meta.failed_batches
    )
    statuses = {
        fields["index"]: fields["status"]
        for name, fields in events
        if name == "batch_finished"
    }
    assert statuses == {1: "failed", 2: "ok"}
    assert merge_payloads
    assert "页1问题" in merge_payloads[0]
    assert "文本问题" in merge_payloads[0]
    assert len(_checkpoint_files(checkpoint_dir)) == 1


def test_single_budget_retry_length_exhausted_reaches_repair_retry() -> None:
    """Single 重发抛 LlmLengthExhaustedError → 不崩，修复重试成功。"""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        bodies.append(body)
        if len(bodies) == 1:
            return _response("首轮截断不可解析", finish_reason="length")
        if len(bodies) == 2:
            return _response("", finish_reason="length")
        return _response(_result_json(summary="修复成功"))

    engine = ReviewEngine(_client(handler))
    doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="<!-- page: 1 -->\n短正文。",
    )
    result, meta = engine.review(_PROMPT, [doc])
    assert meta.mode == "single"
    assert result.verdict.summary == "修复成功"
    assert len(bodies) == 3
    assert bodies[1]["max_tokens"] == 16000
    assert bodies[2]["messages"][-1]["role"] == "user"
    assert "无法解析为合法 JSON" in bodies[2]["messages"][-1]["content"]
    assert meta.repair_retries == 2
    assert meta.salvaged_batches == 0


def test_single_budget_retry_length_exhausted_salvages_first_content() -> None:
    """Single 重发抛 LlmLengthExhaustedError → 首次半截内容抢救成功。"""
    truncated = (
        '{"verdict":{"risk_level":"low","summary":"测试"},"issues":['
        + json.dumps(_issue("问题一"), ensure_ascii=False)
        + ","
        + json.dumps(_issue("问题二", severity="minor"), ensure_ascii=False)
        + ',{"category":"数据","severity":"cri'
    )
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        bodies.append(body)
        if len(bodies) == 1:
            return _response(truncated, finish_reason="length")
        return _response("", finish_reason="length")

    engine = ReviewEngine(_client(handler))
    doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="<!-- page: 1 -->\n短正文。",
    )
    result, meta = engine.review(_PROMPT, [doc])
    assert meta.mode == "single"
    assert meta.salvaged_batches == 1
    assert meta.salvage_causes == ("length",)
    assert [issue.title for issue in result.issues] == ["问题一", "问题二"]
    assert any(
        item.startswith("模型输出未完整闭合") for item in result.limitations
    )
    assert len(bodies) == 2
    assert bodies[1]["max_tokens"] == 16000


def test_single_first_call_carries_configured_max_tokens() -> None:
    """配置 max_tokens 时 single 首次调用显式携带；未配置不传该字段。"""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(_body(request))
        return _response(_result_json(summary="定向结论"))

    doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="<!-- page: 1 -->\n短正文。",
    )
    result, meta = ReviewEngine(
        _client(handler),
        max_tokens=12000,
    ).review(_PROMPT, [doc])
    assert result.verdict.summary == "定向结论"
    assert meta.calls == 1
    assert bodies[0]["max_tokens"] == 12000

    bodies.clear()
    ReviewEngine(_client(handler)).review(_PROMPT, [doc])
    assert "max_tokens" not in bodies[0]


def test_single_explicit_max_tokens_empty_length_retries_16000() -> None:
    """显式 max_tokens 下空正文 finish=length 视同截断并以 16000 重发。"""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        bodies.append(body)
        if len(bodies) == 1:
            return _response("", finish_reason="length")
        return _response(_result_json(summary="重发成功"))

    doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="<!-- page: 1 -->\n短正文。",
    )
    result, meta = ReviewEngine(
        _client(handler),
        max_tokens=1000,
    ).review(_PROMPT, [doc])
    assert result.verdict.summary == "重发成功"
    assert meta.calls == 1
    assert meta.repair_retries == 1
    assert bodies[0]["max_tokens"] == 1000
    assert bodies[1]["max_tokens"] == 16000
    assert bodies[1]["messages"] == bodies[0]["messages"]


def test_map_reduce_first_calls_carry_max_tokens_recovery_unchanged() -> None:
    """map-reduce 各批首次调用携带设置值；重发与合并仍固定 16000。"""
    bodies: list[dict[str, Any]] = []
    page1_calls = 0
    truncated = '{"verdict":{"risk_level":"low","summary":"x"},"issues":[{'

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal page1_calls
        body = _body(request)
        bodies.append(body)
        if _is_merge(body):
            return _response(_result_json(summary="合并"))
        text = _user_text(body)
        if "第1页" in text:
            page1_calls += 1
            if page1_calls == 1:
                return _response(truncated, finish_reason="length")
            return _response(_result_json(summary="部分一"))
        return _response(_result_json(summary="部分二"))

    engine = ReviewEngine(
        _client(handler),
        max_images_per_request=1,
        max_tokens=12000,
    )
    engine.review(_PROMPT, [_vision_doc(2)])
    page1 = [
        body
        for body in bodies
        if not _is_merge(body) and "第1页" in _user_text(body)
    ]
    page2 = [
        body
        for body in bodies
        if not _is_merge(body) and "第2页" in _user_text(body)
    ]
    merges = [body for body in bodies if _is_merge(body)]
    assert page1[0]["max_tokens"] == 12000
    assert page1[1]["max_tokens"] == 16000
    assert page2[0]["max_tokens"] == 12000
    assert merges[0]["max_tokens"] == 16000


def test_engine_rejects_negative_max_tokens() -> None:
    """max_tokens 为负数时构造 ReviewEngine 抛出 ValueError。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return _response(_result_json())

    with pytest.raises(ValueError):
        ReviewEngine(_client(handler), max_tokens=-1)
    with pytest.raises(ValueError):
        ReviewEngine(_client(handler), max_tokens=True)  # type: ignore[arg-type]


def _nested_055_content() -> str:
    """复刻 TASK-055 未设置档请求#1：issues/limitations 嵌在 verdict 内。"""
    return json.dumps(
        {
            "verdict": {
                "risk_level": "low",
                "summary": "总体结论",
                "issues": [_issue("嵌套问题")],
                "limitations": ["嵌套局限"],
            }
        },
        ensure_ascii=False,
    )


def _extra_key_055_content() -> str:
    """复刻 TASK-055 未设置档请求#2：顶层多出 issues_note 额外键。"""
    return json.dumps(
        {
            "verdict": {"risk_level": "low", "summary": "总体结论"},
            "issues": [_issue("问题一")],
            "limitations": ["无法运行代码复算"],
            "issues_note": None,
        },
        ensure_ascii=False,
    )


def _single_doc() -> PaperDocument:
    """构造 single 模式短纯文本文档。

    Returns:
        PaperDocument 实例。
    """
    return PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="# 标题\n<!-- page: 1 -->\n短正文。",
    )


def test_single_nested_output_first_pass_zero_retry() -> None:
    """单次审查收到 TASK-055 嵌套输出首过上移成功，零重发零抢救。"""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(_body(request))
        return _response(_nested_055_content())

    result, meta = ReviewEngine(_client(handler)).review(
        _PROMPT,
        [_single_doc()],
    )
    assert meta.mode == "single"
    assert len(bodies) == 1
    assert meta.calls == 1
    assert meta.repair_retries == 0
    assert meta.salvaged_batches == 0
    assert meta.salvage_causes == ()
    assert result.verdict.risk_level == "low"
    assert result.verdict.summary == "总体结论"
    assert [issue.title for issue in result.issues] == ["嵌套问题"]
    assert result.limitations == ["嵌套局限"]


def test_single_nested_empty_limitations_up_shift_zero_retry() -> None:
    """结论内嵌空 limitations 且顶层缺该字段时同样首过上移。"""
    content = json.dumps(
        {
            "verdict": {
                "risk_level": "low",
                "summary": "总体结论",
                "limitations": [],
            },
            "issues": [_issue("部分问题")],
        },
        ensure_ascii=False,
    )
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(_body(request))
        return _response(content)

    result, meta = ReviewEngine(_client(handler)).review(
        _PROMPT,
        [_single_doc()],
    )
    assert len(bodies) == 1
    assert meta.calls == 1
    assert meta.repair_retries == 0
    assert meta.salvaged_batches == 0
    assert [issue.title for issue in result.issues] == ["部分问题"]
    assert result.limitations == []


def test_single_top_level_extra_key_salvages_structure_cause() -> None:
    """顶层额外键仍入恢复链，抢救标注为 structure 且报告措辞区分。"""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(_body(request))
        return _response(_extra_key_055_content())

    result, meta = ReviewEngine(_client(handler)).review(
        _PROMPT,
        [_single_doc()],
    )
    assert len(bodies) == 2
    assert bodies[1]["max_tokens"] == 16000
    assert meta.calls == 2
    assert meta.repair_retries == 1
    assert meta.salvaged_batches == 1
    assert meta.salvage_causes == ("structure",)
    assert [issue.title for issue in result.issues] == ["问题一"]
    assert any(
        "模型输出结构不符合约定 schema" in item and "嵌套上移" in item
        for item in result.limitations
    )
    assert any(
        "保留 1 条完整问题、丢弃 0 条" in item for item in result.limitations
    )
    assert not any("未完整" in item for item in result.limitations)
    report = {
        "paper": {"id": "pid"},
        "verdict": result.verdict.model_dump(),
        "issues": [issue.model_dump() for issue in result.issues],
        "limitations": list(result.limitations),
        "run": {},
    }
    markdown = render_markdown(report)
    assert "模型输出结构不符合约定 schema" in markdown
    assert "未完整生成" not in markdown


def test_single_finish_length_empty_first_salvages_length_cause() -> None:
    """首次空正文 finish=length 后重发仍截断 → 抢救标注 length。"""
    truncated = (
        '{"verdict":{"risk_level":"low","summary":"测试"},"issues":['
        + json.dumps(_issue("问题一"), ensure_ascii=False)
        + ',{"category":"数据","severity":"cri'
    )
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        bodies.append(body)
        if len(bodies) == 1:
            return _response("", finish_reason="length")
        return _response(truncated, finish_reason="length")

    result, meta = ReviewEngine(
        _client(handler),
        max_tokens=12000,
    ).review(_PROMPT, [_single_doc()])
    assert bodies[0]["max_tokens"] == 12000
    assert bodies[1]["max_tokens"] == 16000
    assert meta.calls == 1
    assert meta.salvaged_batches == 1
    assert meta.salvage_causes == ("length",)
    assert [issue.title for issue in result.issues] == ["问题一"]
    assert any(
        item.startswith("模型输出未完整闭合") for item in result.limitations
    )
    assert not any("结构不符合" in item for item in result.limitations)


def test_salvage_review_json_structure_cause_wording_and_summary() -> None:
    """结构原因抢救的合成结论与局限说明按 ADR-0020 措辞区分。"""
    content = json.dumps(
        {
            "verdict": {"risk_level": "bad", "summary": "x"},
            "issues": [_issue("小问题", severity="minor")],
            "limitations": ["现有局限"],
            "issues_note": None,
        },
        ensure_ascii=False,
    )
    salvaged = salvage_review_json(content, cause="structure")
    assert salvaged is not None
    result, discarded = salvaged
    assert discarded == 0
    assert result.verdict.summary == (
        "模型输出结构不符合约定 schema，以下为抢救保留的问题条目。"
    )
    assert result.limitations[0] == "现有局限"
    assert any(
        "模型输出结构不符合约定 schema" in item and "嵌套上移" in item
        for item in result.limitations
    )
    assert not any("未完整" in item for item in result.limitations)
    markdown = render_markdown(
        {
            "paper": {"id": "pid"},
            "verdict": result.verdict.model_dump(),
            "issues": [issue.model_dump() for issue in result.issues],
            "limitations": list(result.limitations),
            "run": {},
        }
    )
    assert (
        "- 总结：模型输出结构不符合约定 schema，以下为抢救保留的问题条目。"
        in markdown
    )
    assert "未完整生成" not in markdown


def test_map_reduce_extra_key_batch_salvage_marks_structure_cause() -> None:
    """映射归约批次顶层额外键抢救 → 批事件标 structure，正常批不带。"""
    events: list[tuple[str, dict[str, Any]]] = []
    merge_payloads: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            merge_payloads.append(body["messages"][1]["content"])
            return _response(_result_json(summary="合并"))
        if "第1页" in _user_text(body):
            return _response(_extra_key_055_content())
        return _response(_result_json(summary="部分二"))

    engine = ReviewEngine(
        _client(handler),
        max_images_per_request=1,
        on_event=lambda name, fields: events.append((name, fields)),
    )
    _, meta = engine.review(_PROMPT, [_vision_doc(2)])
    assert meta.salvaged_batches == 1
    assert meta.salvage_causes == ("structure",)
    finished = {
        fields["index"]: fields
        for name, fields in events
        if name == "batch_finished"
    }
    assert finished[1]["status"] == "salvaged"
    assert finished[1]["salvage_cause"] == "structure"
    assert "salvage_cause" not in finished[2]
    salvage_events = [
        fields
        for name, fields in events
        if name == "batch_progress" and fields.get("phase") == "salvage"
    ]
    assert salvage_events
    assert salvage_events[0]["salvage_cause"] == "structure"
    assert "结构不符合约定 schema" in salvage_events[0]["detail"]
    assert merge_payloads
    assert "模型输出结构不符合约定 schema" in merge_payloads[0]


def test_ingest_review_json_rejects_055_and_057_extra_keys() -> None:
    """单一摄入函数：嵌套上移成功，额外键（*_note）仍拒绝。"""
    nested = ingest_review_json(_nested_055_content())
    assert nested is not None
    assert [issue.title for issue in nested.issues] == ["嵌套问题"]
    assert nested.limitations == ["嵌套局限"]
    assert ingest_review_json(_extra_key_055_content()) is None
    verdict_note = json.dumps(
        {
            "verdict": {
                "risk_level": "low",
                "summary": "总体结论",
                "issues": [_issue("嵌套问题")],
                "limitations": ["嵌套局限"],
                "issues_note": "说明",
            }
        },
        ensure_ascii=False,
    )
    assert ingest_review_json(verdict_note) is None
    swapped_note = json.dumps(
        {
            "verdict": {
                "risk_level": "low",
                "summary": "总体结论",
                "issues": [_issue("嵌套问题")],
                "limitations": ["嵌套局限"],
                "summary_note": "说明",
            }
        },
        ensure_ascii=False,
    )
    assert ingest_review_json(swapped_note) is None


def test_merge_nested_output_lifted_without_fallback() -> None:
    """Merge 路径同样经统一摄入：嵌套输出上移成功且不触发兜底。"""
    events: list[tuple[str, dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            return _response(_nested_055_content())
        if "第1页" in _user_text(body):
            return _response(_result_json(summary="部分一"))
        return _response(_result_json(summary="部分二"))

    engine = ReviewEngine(
        _client(handler),
        max_images_per_request=1,
        on_event=lambda name, fields: events.append((name, fields)),
    )
    result, meta = engine.review(_PROMPT, [_vision_doc(2)])
    assert meta.warnings == ()
    assert result.verdict.summary == "总体结论"
    assert [issue.title for issue in result.issues] == ["嵌套问题"]
    assert result.limitations == ["嵌套局限"]
    merge_finished = [
        fields for name, fields in events if name == "merge_finished"
    ]
    assert merge_finished[0]["fallback"] is False


def test_merge_extra_key_output_falls_back_deterministic() -> None:
    """Merge 输出残留额外键时统一摄入拒绝并走确定性兜底。"""

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            return _response(_extra_key_055_content())
        if "第1页" in _user_text(body):
            return _response(
                _result_json(summary="部分一", issues=[_issue("问题一")])
            )
        return _response(
            _result_json(summary="部分二", issues=[_issue("问题二")])
        )

    engine = ReviewEngine(
        _client(handler),
        max_images_per_request=1,
    )
    result, meta = engine.review(_PROMPT, [_vision_doc(2)])
    assert any("兜底" in warning for warning in meta.warnings)
    assert result.verdict.summary == "部分一；部分二"
    assert [issue.title for issue in result.issues] == ["问题一", "问题二"]
    assert any("确定性兜底合并" in item for item in result.limitations)


def test_unified_ingest_same_input_same_result_across_paths() -> None:
    """同一嵌套输入在 single 与 map-reduce 各路径得到一致结果。"""
    nested = _nested_055_content()

    def single_handler(request: httpx.Request) -> httpx.Response:
        return _response(nested)

    single_result, single_meta = ReviewEngine(_client(single_handler)).review(
        _PROMPT,
        [_single_doc()],
    )

    def map_handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            return _response(nested)
        return _response(nested)

    map_result, map_meta = ReviewEngine(
        _client(map_handler),
        max_images_per_request=1,
    ).review(_PROMPT, [_vision_doc(2)])
    assert single_meta.mode == "single"
    assert map_meta.mode == "map-reduce"
    assert single_meta.salvaged_batches == 0
    assert map_meta.salvaged_batches == 0
    assert single_meta.repair_retries == 0
    assert map_meta.repair_retries == 0
    assert single_result.model_dump() == map_result.model_dump()
    assert single_result.verdict.summary == "总体结论"
    assert [issue.title for issue in single_result.issues] == ["嵌套问题"]
    assert single_result.limitations == ["嵌套局限"]
