"""单次 / map-reduce 审查编排与解析单元测试。"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from paper_ethical_reviewer.llm.client import LlmClient
from paper_ethical_reviewer.llm.prompt import (
    SYSTEM_PROMPT,
    PaperDocument,
)
from paper_ethical_reviewer.llm.review import (
    MERGE_SYSTEM_PROMPT,
    ReviewEngine,
    ReviewParseError,
    deterministic_merge,
    estimate_tokens,
    parse_review_json,
)

_PROMPT = "审查标准"
_CONTEXT_WINDOW = 1500
_OUTPUT_RESERVE = 100
_BASE_URL = "https://api.example.com/v1"
_API_KEY = "sk-test-secret"


def _issue(
    title: str = "问题一",
    *,
    category: str = "data",
    quote: str = "逐字原文片段",
    severity: str = "major",
    evidence_grade: str = "B",
) -> dict[str, Any]:
    """构造一条合法的问题字典。

    Args:
        title: 问题标题。
        category: 问题类别。
        quote: 证据原文。
        severity: 严重度。
        evidence_grade: 证据等级。

    Returns:
        问题字典。
    """
    return {
        "category": category,
        "severity": severity,
        "evidence_grade": evidence_grade,
        "title": title,
        "description": "问题描述",
        "evidence": [
            {
                "document": "main.pdf",
                "location": "p.1 Fig.1",
                "quote": quote,
            }
        ],
        "rationale": "理由",
        "suggestion": "建议",
    }


def _result_json(
    *,
    risk: str = "low",
    summary: str = "总体结论",
    issues: list[dict[str, Any]] | None = None,
    limitations: list[str] | None = None,
) -> str:
    """构造合法审查结果的 JSON 字符串。

    Args:
        risk: risk_level。
        summary: verdict.summary。
        issues: issues 列表。
        limitations: limitations 列表。

    Returns:
        JSON 字符串。
    """
    payload: dict[str, Any] = {
        "verdict": {"risk_level": risk, "summary": summary},
        "issues": [] if issues is None else issues,
        "limitations": [] if limitations is None else limitations,
    }
    return json.dumps(payload, ensure_ascii=False)


def _nested_result_json(
    *,
    risk: str = "low",
    summary: str = "总体结论",
    issues: list[dict[str, Any]] | None = None,
    limitations: list[str] | None = None,
) -> str:
    """构造 issues/limitations 错位嵌套在 verdict 内的 JSON 字符串。

    Args:
        risk: risk_level。
        summary: verdict.summary。
        issues: 错位嵌套进 verdict 的 issues 列表。
        limitations: 错位嵌套进 verdict 的 limitations 列表。

    Returns:
        JSON 字符串。
    """
    verdict: dict[str, Any] = {
        "risk_level": risk,
        "summary": summary,
        "issues": [] if issues is None else issues,
        "limitations": [] if limitations is None else limitations,
    }
    return json.dumps({"verdict": verdict}, ensure_ascii=False)


def _response(
    content: str,
    *,
    prompt_tokens: int = 10,
    completion_tokens: int = 5,
) -> httpx.Response:
    """构造成功的 HTTP 响应。

    Args:
        content: 模型返回的 content。
        prompt_tokens: 输入 token 数。
        completion_tokens: 输出 token 数。

    Returns:
        httpx.Response 实例。
    """
    body = {
        "model": "test-model",
        "choices": [{"message": {"role": "assistant", "content": content}}],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
        },
    }
    return httpx.Response(200, json=body)


def _make_engine(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    context_window: int = 128000,
    output_reserve_tokens: int = 4000,
) -> ReviewEngine:
    """创建使用 MockTransport 的 ReviewEngine。

    Args:
        handler: MockTransport 处理函数。
        context_window: 上下文窗口 token 数。
        output_reserve_tokens: 输出预留 token 数。

    Returns:
        ReviewEngine 实例。
    """
    client = LlmClient(
        _BASE_URL,
        _API_KEY,
        "test-model",
        transport=httpx.MockTransport(handler),
        sleep=lambda seconds: None,
    )
    return ReviewEngine(
        client,
        context_window=context_window,
        output_reserve_tokens=output_reserve_tokens,
    )


def _small_doc() -> PaperDocument:
    """返回一份短文档。

    Returns:
        PaperDocument 实例。
    """
    return PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="<!-- page: 1 -->\n# 标题\n短正文。",
    )


def _long_doc() -> PaperDocument:
    """返回一份超过单次窗口、需要分成两块的文档。

    Returns:
        PaperDocument 实例。
    """
    markdown = "# 第一节\n" + "甲" * 600 + "\n# 第二节\n" + "乙" * 600 + "\n"
    return PaperDocument(role="main", filename="main.pdf", markdown=markdown)


def _body(request: httpx.Request) -> dict[str, Any]:
    """解析请求体 JSON。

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
        系统消息为 MERGE_SYSTEM_PROMPT 时返回 True。
    """
    messages = body["messages"]
    return messages[0]["content"] == MERGE_SYSTEM_PROMPT


def _extract_doc(user_content: str) -> str:
    """从 user 消息中提取文档正文。

    Args:
        user_content: user 消息内容。

    Returns:
        分隔符之间的文档文本。
    """
    marker = "<<<DOC role=main file=main.pdf>>>\n"
    start = user_content.index(marker) + len(marker)
    end = user_content.index("\n<<<END DOC>>>", start)
    return user_content[start:end]


def test_single_success_with_fenced_json() -> None:
    """单次模式解析围栏 JSON 并记录元信息。"""
    fenced = (
        "```json\n"
        + _result_json(
            risk="medium",
            summary="总体结论",
            issues=[_issue("问题一")],
        )
        + "\n```"
    )
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(_body(request))
        return _response(fenced)

    engine = _make_engine(handler)
    result, meta = engine.review(_PROMPT, [_small_doc()])
    assert result.verdict.risk_level == "medium"
    assert result.verdict.summary == "总体结论"
    assert len(result.issues) == 1
    assert result.issues[0].title == "问题一"
    assert meta.mode == "single"
    assert meta.calls == 1
    assert meta.repair_retries == 0
    assert meta.usage.prompt_tokens == 10
    assert meta.usage.completion_tokens == 5
    assert meta.raw_outputs == (fenced,)
    assert meta.warnings == ()
    assert len(bodies) == 1
    assert bodies[0]["messages"][0]["content"] == SYSTEM_PROMPT
    assert "## 审查标准\n审查标准" in bodies[0]["messages"][1]["content"]


def test_single_parse_failure_repairs_and_succeeds() -> None:
    """单次解析失败后追加纠错消息重试成功。"""
    valid = _result_json(risk="high", summary="修复后结论")
    contents = ["这不是 JSON", valid]
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(_body(request))
        return _response(contents.pop(0))

    engine = _make_engine(handler)
    result, meta = engine.review(_PROMPT, [_small_doc()])
    assert result.verdict.risk_level == "high"
    assert result.verdict.summary == "修复后结论"
    assert meta.mode == "single"
    assert meta.calls == 2
    assert meta.repair_retries == 1
    assert meta.usage.prompt_tokens == 20
    assert meta.usage.completion_tokens == 10
    assert meta.raw_outputs == ("这不是 JSON", valid)
    assert len(bodies) == 2
    repair_messages = bodies[1]["messages"]
    assert len(repair_messages) == 4
    assert repair_messages[2] == {
        "role": "assistant",
        "content": "这不是 JSON",
    }
    assert repair_messages[3]["role"] == "user"
    repair_text = repair_messages[3]["content"]
    assert "上面的输出无法解析为合法 JSON" in repair_text
    assert "原因：" in repair_text
    assert "请只输出符合要求的 JSON 对象。" in repair_text
    assert "顶层必须包含 verdict、issues、limitations" in repair_text
    assert "不得嵌套在 verdict 内" in repair_text


def test_parse_review_json_rejects_nested_issues_limitations() -> None:
    """issues/limitations 嵌套在 verdict 内时抛 ReviewParseError。"""
    nested = _nested_result_json(
        issues=[_issue("嵌套问题")],
        limitations=["无法运行代码复算"],
    )
    with pytest.raises(ReviewParseError):
        parse_review_json(nested)


def test_single_nested_payload_repairs_and_preserves_fields() -> None:
    """首次返回嵌套 JSON 触发修复重试，最终完整保留字段。"""
    nested = _nested_result_json(
        issues=[_issue("嵌套问题")],
        limitations=["无法运行代码复算"],
    )
    valid = _result_json(
        risk="medium",
        summary="修复后结论",
        issues=[_issue("问题一")],
        limitations=["无法运行代码复算", "无 Excel 源数据"],
    )
    contents = [nested, valid]
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(_body(request))
        return _response(contents.pop(0))

    engine = _make_engine(handler)
    result, meta = engine.review(_PROMPT, [_small_doc()])
    assert meta.mode == "single"
    assert meta.repair_retries == 1
    assert meta.calls == 2
    assert len(bodies) == 2
    assert result.verdict.risk_level == "medium"
    assert result.verdict.summary == "修复后结论"
    assert [issue.title for issue in result.issues] == ["问题一"]
    assert result.limitations == ["无法运行代码复算", "无 Excel 源数据"]


def test_single_repair_still_fails_raises() -> None:
    """修复重试仍失败抛出 ReviewParseError。"""
    contents = ["坏输出一", "坏输出二"]

    def handler(request: httpx.Request) -> httpx.Response:
        return _response(contents.pop(0))

    engine = _make_engine(handler)
    with pytest.raises(ReviewParseError):
        engine.review(_PROMPT, [_small_doc()])
    assert contents == []


def test_map_reduce_success() -> None:
    """超长输入走 map-reduce：多块审查后合并成功并累计统计。"""
    partials = [
        _result_json(
            risk="low",
            summary="部分一",
            issues=[_issue("问题一")],
        ),
        _result_json(
            risk="low",
            summary="部分二",
            issues=[_issue("问题二")],
        ),
    ]
    merge_content = _result_json(
        risk="medium",
        summary="合并结论",
        issues=[_issue("问题一"), _issue("问题二")],
    )
    chunk_bodies: list[dict[str, Any]] = []
    merge_bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            merge_bodies.append(body)
            return _response(merge_content)
        chunk_bodies.append(body)
        return _response(partials[len(chunk_bodies) - 1])

    engine = _make_engine(
        handler,
        context_window=_CONTEXT_WINDOW,
        output_reserve_tokens=_OUTPUT_RESERVE,
    )
    result, meta = engine.review(_PROMPT, [_long_doc()])
    assert result.verdict.risk_level == "medium"
    assert result.verdict.summary == "合并结论"
    assert len(result.issues) == 2
    assert len(chunk_bodies) == 2
    assert len(merge_bodies) == 1
    merge_user = merge_bodies[0]["messages"][1]["content"]
    assert "## 分批覆盖信息" in merge_user
    assert "## 各部分审查结果" in merge_user
    merge_payload = json.loads(merge_user.split("## 各部分审查结果\n", 1)[1])
    assert isinstance(merge_payload, list)
    assert len(merge_payload) == 2
    assert merge_payload[0]["verdict"]["summary"] == "部分一"
    assert merge_payload[1]["verdict"]["summary"] == "部分二"
    assert meta.mode == "map-reduce"
    assert meta.calls == 3
    assert meta.repair_retries == 0
    assert meta.usage.prompt_tokens == 30
    assert meta.usage.completion_tokens == 15
    assert len(meta.raw_outputs) == 3
    assert meta.raw_outputs == (
        partials[0],
        partials[1],
        merge_content,
    )
    assert meta.warnings == ()


def test_map_reduce_merge_parse_failure_uses_fallback() -> None:
    """合并解析失败时走确定性兜底：去重、取最高风险、摘要拼接。"""
    duplicate_first = _issue(
        "Duplicate Issue",
        category="Data Integrity",
        quote="Figure 3 repeats Figure 1 data.",
        severity="minor",
    )
    duplicate_second = _issue(
        "duplicate issue",
        category=" data integrity ",
        quote=" figure 3 repeats figure 1 data. ",
        severity="critical",
    )
    other = _issue(
        "Other Issue",
        category="Citation",
        quote="Different quote.",
    )
    partials = [
        _result_json(
            risk="low",
            summary="摘要一",
            issues=[duplicate_first],
        ),
        _result_json(
            risk="high",
            summary="摘要二",
            issues=[duplicate_second, other],
        ),
    ]
    chunk_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal chunk_count
        body = _body(request)
        if _is_merge(body):
            return _response("合并结果不是 JSON")
        chunk_count += 1
        return _response(partials[chunk_count - 1])

    engine = _make_engine(
        handler,
        context_window=_CONTEXT_WINDOW,
        output_reserve_tokens=_OUTPUT_RESERVE,
    )
    result, meta = engine.review(_PROMPT, [_long_doc()])
    assert [issue.title for issue in result.issues] == [
        "Duplicate Issue",
        "Other Issue",
    ]
    assert result.verdict.risk_level == "high"
    assert result.verdict.summary == "摘要一；摘要二"
    assert meta.mode == "map-reduce"
    assert meta.calls == 3
    assert meta.repair_retries == 0
    assert len(meta.raw_outputs) == 3
    assert meta.raw_outputs[-1] == "合并结果不是 JSON"
    assert meta.warnings
    assert "兜底" in meta.warnings[0]


def test_deterministic_merge_empty_partials() -> None:
    """无部分结果时兜底合并返回 none 与非空占位摘要。"""
    merged = deterministic_merge([])
    assert merged.verdict.risk_level == "none"
    assert merged.verdict.summary
    assert merged.issues == []
    assert merged.limitations == []


def test_deterministic_merge_limitations_and_grade() -> None:
    """兜底合并对 limitations 并集去重，并保留首个问题的 evidence_grade。"""
    partial_one = parse_review_json(
        _result_json(
            risk="low",
            summary="摘要一",
            issues=[_issue("问题一", evidence_grade="C")],
            limitations=["无法运行代码复算", "无 Excel 源数据"],
        )
    )
    partial_two = parse_review_json(
        _result_json(
            risk="medium",
            summary="摘要二",
            issues=[_issue("问题二", evidence_grade="A")],
            limitations=["无 Excel 源数据", "无法联网检索"],
        )
    )
    merged = deterministic_merge([partial_one, partial_two])
    assert merged.limitations == [
        "无法运行代码复算",
        "无 Excel 源数据",
        "无法联网检索",
    ]
    assert [issue.evidence_grade for issue in merged.issues] == ["C", "A"]


def test_merge_prompt_mentions_new_fields() -> None:
    """合并 system 提示词要求保留 evidence_grade 与 limitations。"""
    assert '"evidence_grade"' in MERGE_SYSTEM_PROMPT
    assert "A > B > C > D" in MERGE_SYSTEM_PROMPT
    assert '"limitations"' in MERGE_SYSTEM_PROMPT
    assert "分批覆盖信息" in MERGE_SYSTEM_PROMPT
    assert "全篇视角" in MERGE_SYSTEM_PROMPT
    assert "不得保留" in MERGE_SYSTEM_PROMPT


def _merge_payload(body: dict[str, Any]) -> list[dict[str, Any]]:
    """从合并请求 user 内容中提取各部分结果 JSON 数组。

    Args:
        body: 请求体字典。

    Returns:
        各部分结果字典列表。
    """
    user = body["messages"][1]["content"]
    marker = "## 各部分审查结果\n"
    return json.loads(user.split(marker, 1)[1])


def _chunk_user_text(body: dict[str, Any]) -> str:
    """拼接批次请求 user 内容中的全部文本部分。

    Args:
        body: 请求体字典。

    Returns:
        合并后的文本。
    """
    content = body["messages"][1]["content"]
    if isinstance(content, str):
        return content
    return "".join(
        part["text"] for part in content if part.get("type") == "text"
    )


def test_map_reduce_text_path_injects_batch_context_and_merge_union() -> None:
    """文本 map-reduce：批提示含页集/总页数/其余批声明，merge 含并集。"""
    markdown = "".join(
        f"<!-- page: {n} -->\n# 第{n}页\n" + "丙" * 400 + "\n"
        for n in range(1, 5)
    )
    doc = PaperDocument(role="main", filename="main.pdf", markdown=markdown)
    chunk_bodies: list[dict[str, Any]] = []
    merge_bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            merge_bodies.append(body)
            return _response(_result_json(risk="low", summary="合并"))
        chunk_bodies.append(body)
        return _response(_result_json(risk="low", summary="部分"))

    engine = _make_engine(
        handler,
        context_window=_CONTEXT_WINDOW,
        output_reserve_tokens=_OUTPUT_RESERVE,
    )
    engine.review(_PROMPT, [doc])
    assert len(chunk_bodies) >= 2
    for index, body in enumerate(chunk_bodies, start=1):
        text = _chunk_user_text(body)
        assert "## 批次上下文" in text
        assert f"属第 {index}/{len(chunk_bodies)} 批" in text
        assert "共 4 页" in text
        assert "其余页由其他批次覆盖" in text
        assert "合并阶段将汇总全篇" in text
        assert "本批 limitations 只写本批材料/能力边界" in text
        assert "不得声称" in text
        assert "全文未提供" in text
    merge_user = merge_bodies[0]["messages"][1]["content"]
    assert "## 分批覆盖信息" in merge_user
    assert "本次审查共" in merge_user
    assert "页集并集" in merge_user
    assert "已覆盖全部文档的所有页面（全篇覆盖）" in merge_user
    assert "不得原样保留" in merge_user
    assert "跨部分一致性受限" in merge_user
    assert "必须如实保留" in merge_user
    assert len(_merge_payload(merge_bodies[0])) == len(chunk_bodies)


def test_map_reduce_vision_path_injects_batch_context_and_merge_union() -> None:
    """Vision map-reduce：每批含页集上下文，merge 含并集与全篇覆盖声明。"""
    chunk_bodies: list[dict[str, Any]] = []
    merge_bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            merge_bodies.append(body)
            return _response(_result_json(risk="low", summary="合并"))
        chunk_bodies.append(body)
        return _response(_result_json(risk="low", summary="部分"))

    client = LlmClient(
        _BASE_URL,
        _API_KEY,
        "test-model",
        transport=httpx.MockTransport(handler),
        sleep=lambda seconds: None,
    )
    engine = ReviewEngine(client, max_images_per_request=1)
    result, meta = engine.review(_PROMPT, [_paged_doc(2)])
    assert result.verdict.summary == "合并"
    assert meta.mode == "map-reduce"
    assert len(chunk_bodies) == 2
    first = _chunk_user_text(chunk_bodies[0])
    second = _chunk_user_text(chunk_bodies[1])
    assert "第 1 页" in first
    assert "共 2 页" in first
    assert "其余页由其他批次覆盖" in first
    assert "本批 limitations 只写本批材料/能力边界" in first
    assert "第 2 页" in second
    assert "共 2 页" in second
    merge_user = merge_bodies[0]["messages"][1]["content"]
    assert "main.pdf：第 1–2 页（该文档共 2 页，已覆盖全部页面）" in (
        merge_user
    )
    assert "全篇覆盖" in merge_user
    assert len(_merge_payload(merge_bodies[0])) == 2


def test_batch_context_marks_uncovered_pages() -> None:
    """部分页未覆盖时 merge 提示不声明全篇覆盖。"""
    from paper_ethical_reviewer.llm.review import (
        BatchScope,
        _batch_context_text,
        _merge_context_text,
    )

    scope = BatchScope(
        index=1,
        total=2,
        filename="main.pdf",
        pages=(1, 2, 3),
        document_pages=(1, 2, 3, 4),
    )
    batch_text = _batch_context_text(scope)
    assert "第 1–3 页" in batch_text
    assert "main.pdf 共 4 页" in batch_text
    assert "其余页由其他批次覆盖" in batch_text
    context = _merge_context_text(
        [scope],
        {"main.pdf": (1, 2, 3, 4)},
    )
    assert "未覆盖全部页面" in context
    assert "页集并集未确认覆盖全部页面" in context
    assert "全篇覆盖）" not in context


def test_merge_context_reconciles_and_lists_union() -> None:
    """并集覆盖全部页面时 merge 提示明确调和单批局部视角 limitations。"""
    from paper_ethical_reviewer.llm.review import (
        BatchScope,
        _merge_context_text,
    )

    scopes = [
        BatchScope(1, 3, "main.pdf", (1, 2), (1, 2, 3)),
        BatchScope(2, 3, "main.pdf", (3,), (1, 2, 3)),
    ]
    context = _merge_context_text(scopes, {"main.pdf": (1, 2, 3)})
    assert "本次审查共 2 个批次" in context
    assert "- 第 1 批（main.pdf）：第 1–2 页" in context
    assert "- 第 2 批（main.pdf）：第 3 页" in context
    assert "main.pdf：第 1–3 页（该文档共 3 页，已覆盖全部页面）" in (context)
    assert "上述页集并集已覆盖全部文档的所有页面（全篇覆盖）。" in context
    assert "不得原样保留" in context
    assert "跨部分一致性受限" in context
    assert "必须如实保留" in context


def test_map_reduce_chunks_cover_all_page_anchors() -> None:
    """切块后每个页码锚点至少出现在一个块中，且块不超预算。"""
    markdown = "".join(
        f"<!-- page: {n} -->\n# 第{n}页\n" + "丙" * 500 + "\n"
        for n in range(1, 5)
    )
    doc = PaperDocument(role="main", filename="main.pdf", markdown=markdown)
    chunk_texts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            return _response(_result_json())
        user_content = body["messages"][1]["content"]
        chunk_texts.append(_extract_doc(user_content))
        return _response(_result_json(risk="none", summary="部分"))

    engine = _make_engine(
        handler,
        context_window=_CONTEXT_WINDOW,
        output_reserve_tokens=_OUTPUT_RESERVE,
    )
    result, meta = engine.review(_PROMPT, [doc])
    assert result.verdict.risk_level == "low"
    assert meta.mode == "map-reduce"
    assert len(chunk_texts) >= 2
    for n in range(1, 5):
        anchor = f"<!-- page: {n} -->"
        assert any(anchor in text for text in chunk_texts), anchor
    budget = (
        _CONTEXT_WINDOW
        - _OUTPUT_RESERVE
        - estimate_tokens(SYSTEM_PROMPT)
        - estimate_tokens(_PROMPT)
        - 256
    )
    for text in chunk_texts:
        assert estimate_tokens(text) <= budget


def test_map_reduce_chunk_repair_counts_retry() -> None:
    """map-reduce 中分块解析失败触发一次修复重试并计入统计。"""
    valid_partial = _result_json(risk="low", summary="部分")
    calls: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        calls.append(body)
        if _is_merge(body):
            return _response(_result_json(risk="low", summary="合并"))
        # 第一块首次返回坏内容，其修复请求返回合法部分结果。
        if len(calls) == 1:
            return _response("坏输出")
        return _response(valid_partial)

    engine = _make_engine(
        handler,
        context_window=_CONTEXT_WINDOW,
        output_reserve_tokens=_OUTPUT_RESERVE,
    )
    result, meta = engine.review(_PROMPT, [_long_doc()])
    assert result.verdict.summary == "合并"
    assert meta.mode == "map-reduce"
    assert meta.repair_retries == 1
    # 2 块各 1 次 + 1 次修复 + 1 次合并
    assert meta.calls == 4
    assert len(meta.raw_outputs) == 4
    assert meta.raw_outputs[0] == "坏输出"


def test_estimate_tokens_basic() -> None:
    """estimate_tokens 按 ASCII 0.25、非 ASCII 1 向上取整。"""
    cases = [
        ("", 0),
        ("abcd", 1),
        ("abcde", 2),
        ("a" * 400, 100),
        ("a" * 401, 101),
        ("中", 1),
        ("中文", 2),
        ("a中", 2),
    ]
    for text, expected in cases:
        assert estimate_tokens(text) == expected


def test_parse_review_json_extracts_embedded_object() -> None:
    """解析器可从带前后缀文本中提取首个到最后一个花括号。"""
    raw = "说明文字 " + _result_json(risk="none", summary="好") + " 尾巴"
    result = parse_review_json(raw)
    assert result.verdict.risk_level == "none"
    assert result.verdict.summary == "好"


def test_parse_review_json_plain_fence() -> None:
    """无 json 标注的代码块围栏同样可剥离。"""
    raw = "```\n" + _result_json(risk="low", summary="围栏") + "\n```"
    result = parse_review_json(raw)
    assert result.verdict.summary == "围栏"


def test_parse_review_json_failures() -> None:
    """空内容、非法 JSON 与 schema 不合法均抛 ReviewParseError。"""
    for raw in ("", "   ", "不是 JSON", "[1, 2, 3]"):
        with pytest.raises(ReviewParseError):
            parse_review_json(raw)
    invalid_schema = json.dumps(
        {"verdict": {"risk_level": "bad", "summary": "x"}, "issues": []}
    )
    with pytest.raises(ReviewParseError):
        parse_review_json(invalid_schema)


def test_budget_too_small_raises_value_error() -> None:
    """分块预算小于 512 token 时抛出 ValueError。"""

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("不应发起 LLM 调用")

    engine = _make_engine(
        handler,
        context_window=700,
        output_reserve_tokens=100,
    )
    doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="甲" * 2000,
    )
    with pytest.raises(ValueError):
        engine.review(_PROMPT, [doc])


def _synthetic_page_image(page_no: int) -> Any:
    """构造合成页面图像。

    Args:
        page_no: 页码。

    Returns:
        PageImage 实例。
    """
    from paper_ethical_reviewer.render import PageImage

    return PageImage(
        page_no=page_no,
        png_bytes=b"\x89PNG\r\n\x1a\n" + bytes([page_no]),
        width_px=10,
        height_px=10,
        dpi=150,
    )


def _paged_doc(pages: int) -> PaperDocument:
    """构造指定页数、每页带短文本与图像的文档。

    Args:
        pages: 页数。

    Returns:
        PaperDocument 实例。
    """
    markdown = "".join(
        f"<!-- page: {n} -->\n第{n}页短文本。\n" for n in range(1, pages + 1)
    )
    images = tuple(_synthetic_page_image(n) for n in range(1, pages + 1))
    return PaperDocument(
        role="main",
        filename="main.pdf",
        markdown=markdown,
        images=images,
    )


def test_estimate_image_tokens_matrix() -> None:
    """图像 token 估算按 DPI 实测矩阵取值。"""
    from paper_ethical_reviewer.llm.review import estimate_image_tokens

    assert estimate_image_tokens(100) == 596
    assert estimate_image_tokens(150) == 982
    assert estimate_image_tokens(200) == 982


@pytest.mark.parametrize("bad", [0, 11, -1, True])
def test_max_images_per_request_validation(bad: Any) -> None:
    """单请求图像数上限只允许 1~10（硬上限 10）。"""
    with pytest.raises(ValueError):
        ReviewEngine(
            LlmClient(
                _BASE_URL,
                _API_KEY,
                "test-model",
                transport=httpx.MockTransport(
                    lambda request: _response(_result_json())
                ),
            ),
            max_images_per_request=bad,
        )


def test_single_request_with_images_contains_image_parts() -> None:
    """图像数不超过上限且 fit 时走单次调用，请求含 image_url。"""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(_body(request))
        return _response(_result_json())

    engine = _make_engine(handler)
    result, meta = engine.review(_PROMPT, [_paged_doc(2)])
    assert result.verdict.risk_level == "low"
    assert meta.mode == "single"
    assert len(bodies) == 1
    content = bodies[0]["messages"][1]["content"]
    assert isinstance(content, list)
    image_parts = [part for part in content if part.get("type") == "image_url"]
    assert len(image_parts) == 2
    assert meta.image_batches == (("main.pdf", (1, 2)),)
    assert meta.image_count == 2


@pytest.mark.parametrize(
    ("pages", "expected_batches"),
    [
        (8, [8]),
        (9, [8, 1]),
        (10, [8, 2]),
        (11, [8, 3]),
    ],
)
def test_image_batching_boundaries(
    pages: int,
    expected_batches: list[int],
) -> None:
    """8/9/10/11 图按单请求上限 8 分批，merge 不带图像。"""
    chunk_bodies: list[dict[str, Any]] = []
    merge_bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            merge_bodies.append(body)
            return _response(_result_json(risk="low", summary="合并"))
        chunk_bodies.append(body)
        return _response(_result_json(risk="low", summary="部分"))

    engine = _make_engine(handler)
    result, meta = engine.review(_PROMPT, [_paged_doc(pages)])
    expected_summary = "部分" if pages == 8 else "合并"
    assert result.verdict.summary == expected_summary
    batch_sizes = []
    seen_pages: list[int] = []
    for body in chunk_bodies:
        content = body["messages"][1]["content"]
        assert isinstance(content, list)
        image_count = sum(
            1 for part in content if part.get("type") == "image_url"
        )
        assert 1 <= image_count <= 8
        batch_sizes.append(image_count)
    assert batch_sizes == expected_batches
    for _, batch_pages in meta.image_batches:
        assert len(batch_pages) <= 8
        seen_pages.extend(batch_pages)
    assert sorted(seen_pages) == list(range(1, pages + 1))
    assert meta.image_count == pages
    if pages == 8:
        assert meta.mode == "single"
        assert merge_bodies == []
    else:
        assert meta.mode == "map-reduce"
        assert len(merge_bodies) == 1
        assert isinstance(merge_bodies[0]["messages"][1]["content"], str)


def test_image_tokens_affect_single_fit_decision() -> None:
    """图像 token 计入单次调用预算，超窗时改走 map-reduce。"""
    doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="<!-- page: 1 -->\n" + "甲" * 800,
        images=(_synthetic_page_image(1),),
    )
    base = (
        estimate_tokens(SYSTEM_PROMPT)
        + estimate_tokens(_PROMPT)
        + estimate_tokens(doc.markdown)
    )
    context_window = base + _OUTPUT_RESERVE + 200
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(_body(request))
        if _is_merge(_body(request)):
            return _response(_result_json(risk="low", summary="合并"))
        return _response(_result_json(risk="low", summary="部分"))

    engine = _make_engine(
        handler,
        context_window=context_window,
        output_reserve_tokens=_OUTPUT_RESERVE,
    )
    result, meta = engine.review(_PROMPT, [doc])
    assert engine._fits_single(_PROMPT, [doc]) is False
    assert meta.mode == "map-reduce"
    assert meta.image_count == 1
    del result


def test_global_context_extracts_title_abstract_headings_and_caps() -> None:
    """全局上下文含标题/摘要/章节标题/总页数且受 token 上限约束。"""
    from paper_ethical_reviewer.llm.review import (
        GLOBAL_CONTEXT_MAX_TOKENS,
        _build_global_context,
    )

    markdown = (
        "<!-- page: 1 -->\n"
        "# 论文标题\n"
        "## Abstract\n\n"
        "这是摘要首段。\n\n"
        "第二段不应进入摘要。\n"
        "## 1 Introduction\n正文一\n"
        "## 2 Methods\n正文二\n"
        "<!-- page: 2 -->\n正文三\n"
    )
    doc = PaperDocument(role="main", filename="main.pdf", markdown=markdown)
    context = _build_global_context([doc], {"main.pdf": (1, 2)})
    assert "main.pdf（共 2 页）" in context
    assert "论文标题" in context
    assert "这是摘要首段。" in context
    assert "第二段不应进入摘要" not in context
    assert "1 Introduction" in context
    assert "2 Methods" in context
    assert estimate_tokens(context) <= GLOBAL_CONTEXT_MAX_TOKENS

    huge = (
        "# " + "标" * 400 + "\n"
        "## Abstract\n\n" + "摘" * 4000 + "\n"
        "## " + "节" * 2000 + "\n"
    )
    huge_doc = PaperDocument(role="main", filename="huge.pdf", markdown=huge)
    capped = _build_global_context([huge_doc], {"huge.pdf": (1,)})
    assert estimate_tokens(capped) <= GLOBAL_CONTEXT_MAX_TOKENS
    assert capped.endswith("…")


def test_vision_map_reduce_batches_only_own_pages_with_global_context() -> None:
    """Vision 分批：每批仅本批页正文 + 全局上下文，merge 含全局与跨批核对。"""
    markdown = (
        "<!-- page: 1 -->\n"
        "# 跨页标题\n"
        "## Abstract\n\n"
        "全局摘要段。\n"
        "## 1 Intro\n"
        "PAGE-1-ONLY " + "甲" * 200 + "\n"
        "<!-- page: 2 -->\n"
        "PAGE-2-ONLY " + "乙" * 200 + "\n"
        "<!-- page: 3 -->\n"
        "PAGE-3-ONLY " + "丙" * 200 + "\n"
        "<!-- page: 4 -->\n"
        "PAGE-4-ONLY " + "丁" * 200 + "\n"
    )
    images = tuple(_synthetic_page_image(n) for n in range(1, 5))
    doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown=markdown,
        images=images,
    )
    chunk_bodies: list[dict[str, Any]] = []
    merge_bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            merge_bodies.append(body)
            return _response(_result_json(risk="low", summary="合并"))
        chunk_bodies.append(body)
        return _response(_result_json(risk="low", summary="部分"))

    client = LlmClient(
        _BASE_URL,
        _API_KEY,
        "test-model",
        transport=httpx.MockTransport(handler),
        sleep=lambda seconds: None,
    )
    engine = ReviewEngine(client, max_images_per_request=2)
    result, meta = engine.review(_PROMPT, [doc])
    assert result.verdict.summary == "合并"
    assert meta.mode == "map-reduce"
    assert len(chunk_bodies) == 2
    first = _chunk_user_text(chunk_bodies[0])
    second = _chunk_user_text(chunk_bodies[1])
    for text in (first, second):
        assert "## 全局上下文" in text
        assert "跨页标题" in text
        assert "全局摘要段" in text
        assert "main.pdf（共 4 页）" in text
    assert "PAGE-1-ONLY" in first
    assert "PAGE-2-ONLY" in first
    assert "PAGE-3-ONLY" not in first
    assert "PAGE-4-ONLY" not in first
    assert "PAGE-3-ONLY" in second
    assert "PAGE-4-ONLY" in second
    assert "PAGE-1-ONLY" not in second
    assert "PAGE-2-ONLY" not in second
    merge_user = merge_bodies[0]["messages"][1]["content"]
    assert "## 全局上下文" in merge_user
    assert "跨批矛盾核对" in merge_user
    assert "## 分批覆盖信息" in merge_user
    assert "已覆盖全部文档的所有页面（全篇覆盖）" in merge_user
    assert meta.text_batches == (("main.pdf", (1, 2)), ("main.pdf", (3, 4)))
    assert meta.global_context_chars > 0
    assert "跨批矛盾核对" in MERGE_SYSTEM_PROMPT


def test_text_map_reduce_batches_include_global_context_only_own_text() -> None:
    """文本 map-reduce：每批含全局上下文且无他批正文，merge 含跨批核对。"""
    markdown = (
        "<!-- page: 1 -->\n# 文档标题\n"
        "PAGE-1-ONLY "
        + "字" * 400
        + "\n".join(
            f"<!-- page: {n} -->\nPAGE-{n}-ONLY " + "字" * 400 + "\n"
            for n in range(2, 5)
        )
    )
    doc = PaperDocument(role="main", filename="main.pdf", markdown=markdown)
    chunk_bodies: list[dict[str, Any]] = []
    merge_bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            merge_bodies.append(body)
            return _response(_result_json(risk="low", summary="合并"))
        chunk_bodies.append(body)
        return _response(_result_json(risk="low", summary="部分"))

    engine = _make_engine(
        handler,
        context_window=1400,
        output_reserve_tokens=100,
    )
    result, meta = engine.review(_PROMPT, [doc])
    assert result.verdict.summary == "合并"
    assert meta.mode == "map-reduce"
    assert len(chunk_bodies) >= 2
    texts = [_chunk_user_text(body) for body in chunk_bodies]
    for text in texts:
        assert "## 全局上下文" in text
        assert "main.pdf（共 4 页）" in text
        markers = [
            f"PAGE-{n}-ONLY" for n in range(1, 5) if f"PAGE-{n}-ONLY" in text
        ]
        assert len(markers) == 1
    merge_user = merge_bodies[0]["messages"][1]["content"]
    assert "## 全局上下文" in merge_user
    assert "跨批矛盾核对" in merge_user
    assert "已覆盖全部文档的所有页面（全篇覆盖）" in merge_user
    assert meta.global_context_chars > 0
    assert len(meta.text_batches) == len(chunk_bodies)


def test_single_path_keeps_no_global_context() -> None:
    """单调用路径（文本与图像）不注入全局上下文或批次上下文。"""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(_body(request))
        return _response(_result_json(risk="low", summary="单次"))

    text_doc = PaperDocument(
        role="main",
        filename="main.pdf",
        markdown="<!-- page: 1 -->\n# 标题\n## Abstract\n\n摘要段。\n",
    )
    engine = _make_engine(handler)
    _, meta = engine.review(_PROMPT, [text_doc])
    user = bodies[0]["messages"][1]["content"]
    assert isinstance(user, str)
    assert user == (
        f"## 审查标准\n{_PROMPT}\n\n## 论文文本\n"
        "<<<DOC role=main file=main.pdf>>>\n"
        "<!-- page: 1 -->\n# 标题\n## Abstract\n\n摘要段。\n"
        "<<<END DOC>>>"
    )
    assert meta.text_batches == ()
    assert meta.global_context_chars == 0

    bodies.clear()
    vision_client = LlmClient(
        _BASE_URL,
        _API_KEY,
        "test-model",
        transport=httpx.MockTransport(handler),
        sleep=lambda seconds: None,
    )
    vision_engine = ReviewEngine(vision_client, max_images_per_request=8)
    _, vision_meta = vision_engine.review(_PROMPT, [_paged_doc(2)])
    vision_text = _chunk_user_text(bodies[0])
    assert "## 全局上下文" not in vision_text
    assert "## 批次上下文" not in vision_text
    assert vision_meta.text_batches == ()
    assert vision_meta.global_context_chars == 0


def test_batch_nested_verdict_fields_normalized_without_repair() -> None:
    """批次嵌套 JSON 无损上移归位，不触发修复重试以控制 prompt 成本。"""
    nested = _nested_result_json(
        risk="low",
        summary="部分结论",
        issues=[_issue("嵌套问题")],
        limitations=["无法运行代码复算"],
    )
    calls: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        calls.append(body)
        if _is_merge(body):
            return _response(_result_json(risk="low", summary="合并"))
        return _response(nested)

    engine = _make_engine(
        handler,
        context_window=_CONTEXT_WINDOW,
        output_reserve_tokens=_OUTPUT_RESERVE,
    )
    result, meta = engine.review(_PROMPT, [_long_doc()])
    assert result.verdict.summary == "合并"
    assert meta.mode == "map-reduce"
    assert meta.repair_retries == 0
    assert meta.calls == 3
    merge_payload = _merge_payload(calls[-1])
    assert merge_payload[0]["issues"][0]["title"] == "嵌套问题"
    assert merge_payload[0]["limitations"] == ["无法运行代码复算"]
