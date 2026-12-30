"""OpenAI 兼容客户端离线单元测试（httpx.MockTransport）。"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from paper_ethical_reviewer.llm.client import LlmClient, LlmError
from paper_ethical_reviewer.llm.schema import review_response_format

_BASE_URL = "https://api.example.com/v1"
_API_KEY = "sk-test-secret-key"
_MODEL = "test-model"


def _ok_body(
    content: str = '{"verdict": {}}',
    *,
    model: str | None = _MODEL,
    usage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构造成功的 chat completions 响应体。

    Args:
        content: choices[0].message.content。
        model: 响应 model 字段；None 表示省略。
        usage: usage 字段；None 表示省略。

    Returns:
        响应体字典。
    """
    body: dict[str, Any] = {
        "choices": [{"message": {"role": "assistant", "content": content}}]
    }
    if model is not None:
        body["model"] = model
    if usage is not None:
        body["usage"] = usage
    return body


def _make_client(
    handler: Callable[[httpx.Request], httpx.Response],
    **kwargs: Any,
) -> tuple[LlmClient, list[httpx.Request], list[float]]:
    """创建带 MockTransport 与记录型 sleep 的客户端。

    Args:
        handler: MockTransport 处理函数。
        **kwargs: 透传给 LlmClient 的关键字参数。

    Returns:
        元组 ``(client, requests, sleeps)``。
    """
    requests: list[httpx.Request] = []
    sleeps: list[float] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    client = LlmClient(
        _BASE_URL,
        _API_KEY,
        _MODEL,
        transport=httpx.MockTransport(wrapped),
        sleep=sleeps.append,
        **kwargs,
    )
    return client, requests, sleeps


def _json_body(request: httpx.Request) -> dict[str, Any]:
    """解析请求体 JSON。

    Args:
        request: 发出的 HTTP 请求。

    Returns:
        请求体字典。
    """
    return json.loads(request.content.decode("utf-8"))


_MESSAGES = [{"role": "user", "content": "你好"}]


def test_success_parses_content_usage_model() -> None:
    """成功响应解析 content、usage、model，且请求格式正确。"""
    body = _ok_body(
        '{"ok": true}',
        model="test-model-2026",
        usage={"prompt_tokens": 11, "completion_tokens": 7},
    )
    client, requests, sleeps = _make_client(
        lambda request: httpx.Response(200, json=body)
    )
    response = client.chat(_MESSAGES)
    assert response.content == '{"ok": true}'
    assert response.usage.prompt_tokens == 11
    assert response.usage.completion_tokens == 7
    assert response.model == "test-model-2026"
    assert sleeps == []
    assert len(requests) == 1
    request = requests[0]
    assert str(request.url) == f"{_BASE_URL}/chat/completions"
    assert request.method == "POST"
    assert request.headers["Authorization"] == f"Bearer {_API_KEY}"
    assert request.headers["Content-Type"] == "application/json"
    payload = _json_body(request)
    assert payload["model"] == _MODEL
    assert payload["messages"] == _MESSAGES
    assert payload["response_format"] == review_response_format()
    assert payload["response_format"]["type"] == "json_schema"
    json_schema = payload["response_format"]["json_schema"]
    assert json_schema["strict"] is True
    assert json_schema["name"] == "paper_ethical_review_result"
    assert json_schema["schema"]["required"] == [
        "verdict",
        "issues",
        "limitations",
    ]
    assert "temperature" not in payload
    assert "reasoning_effort" not in payload


def test_reasoning_effort_included_only_when_set() -> None:
    """reasoning_effort 非空才传入请求体。"""
    client, requests, _ = _make_client(
        lambda request: httpx.Response(200, json=_ok_body()),
        reasoning_effort="high",
    )
    client.chat(_MESSAGES)
    assert _json_body(requests[0])["reasoning_effort"] == "high"

    client2, requests2, _ = _make_client(
        lambda request: httpx.Response(200, json=_ok_body()),
        reasoning_effort="",
    )
    client2.chat(_MESSAGES)
    assert "reasoning_effort" not in _json_body(requests2[0])


def test_response_format_can_be_disabled() -> None:
    """response_format_json=False 时不传 response_format。"""
    client, requests, _ = _make_client(
        lambda request: httpx.Response(200, json=_ok_body())
    )
    client.chat(_MESSAGES, response_format_json=False)
    assert "response_format" not in _json_body(requests[0])


def test_response_format_400_degrades_steps_and_persists() -> None:
    """response_format 被 400 拒绝时按 schema → object → 不传逐级降级并保持。"""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = _json_body(request)
        bodies.append(payload)
        if "response_format" in payload:
            return httpx.Response(400, json={"error": "unsupported parameter"})
        return httpx.Response(200, json=_ok_body('{"ok": 1}'))

    client, requests, sleeps = _make_client(handler)
    first = client.chat(_MESSAGES)
    assert first.content == '{"ok": 1}'
    assert len(requests) == 3
    assert bodies[0]["response_format"]["type"] == "json_schema"
    assert bodies[1]["response_format"] == {"type": "json_object"}
    assert "response_format" not in bodies[2]
    assert sleeps == []

    second = client.chat(_MESSAGES)
    assert second.content == '{"ok": 1}'
    assert len(requests) == 4
    assert "response_format" not in bodies[3]
    assert sleeps == []


def test_json_schema_400_falls_back_to_json_object_only() -> None:
    """仅 json_schema 被拒时回退 json_object，后续调用保持 json_object。"""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = _json_body(request)
        bodies.append(payload)
        response_format = payload.get("response_format")
        if (
            isinstance(response_format, dict)
            and response_format.get("type") == "json_schema"
        ):
            return httpx.Response(
                400,
                json={"error": "json_schema not supported"},
            )
        return httpx.Response(200, json=_ok_body('{"ok": 1}'))

    client, requests, sleeps = _make_client(handler)
    first = client.chat(_MESSAGES)
    assert first.content == '{"ok": 1}'
    assert len(requests) == 2
    assert bodies[0]["response_format"]["type"] == "json_schema"
    assert bodies[1]["response_format"] == {"type": "json_object"}
    assert sleeps == []

    second = client.chat(_MESSAGES)
    assert second.content == '{"ok": 1}'
    assert len(requests) == 3
    assert bodies[2]["response_format"] == {"type": "json_object"}
    assert sleeps == []


def test_json_schema_422_and_json_object_422_fall_back_to_none() -> None:
    """422 同样逐级降级：json_schema → json_object → 不传。"""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = _json_body(request)
        bodies.append(payload)
        if "response_format" in payload:
            return httpx.Response(422, json={"error": "invalid"})
        return httpx.Response(200, json=_ok_body('{"ok": 1}'))

    client, requests, sleeps = _make_client(handler)
    first = client.chat(_MESSAGES)
    assert first.content == '{"ok": 1}'
    assert len(requests) == 3
    assert bodies[0]["response_format"]["type"] == "json_schema"
    assert bodies[1]["response_format"] == {"type": "json_object"}
    assert "response_format" not in bodies[2]
    assert sleeps == []

    client.chat(_MESSAGES)
    assert len(requests) == 4
    assert "response_format" not in bodies[3]


def test_image_rejection_400_does_not_degrade_json_mode() -> None:
    """图像被拒的 400 不误判为 response_format 不支持，也不关闭 JSON 模式。"""
    bodies: list[dict[str, Any]] = []
    multimodal = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "看图"},
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/png;base64,AAAA"},
                },
            ],
        }
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        payload = _json_body(request)
        bodies.append(payload)
        if len(bodies) == 1:
            return httpx.Response(
                400,
                json={
                    "error": {
                        "message": (
                            "The image or video data is invalid. "
                            "Please check the file, URL, or base64 encoding."
                        )
                    }
                },
            )
        return httpx.Response(200, json=_ok_body('{"ok": 1}'))

    client, requests, sleeps = _make_client(handler)
    with pytest.raises(LlmError) as excinfo:
        client.chat(multimodal)
    assert excinfo.value.status_code == 400
    assert len(requests) == 1
    assert "response_format" in bodies[0]
    assert sleeps == []

    response = client.chat(_MESSAGES)
    assert response.content == '{"ok": 1}'
    assert len(requests) == 2
    assert bodies[1]["response_format"]["type"] == "json_schema"


def test_422_also_degrades() -> None:
    """带 response_format 收到 422 同样触发逐级降级。"""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = _json_body(request)
        bodies.append(payload)
        if "response_format" in payload:
            return httpx.Response(422, json={"error": "invalid"})
        return httpx.Response(200, json=_ok_body())

    client, requests, _ = _make_client(handler)
    response = client.chat(_MESSAGES)
    assert response.content == '{"verdict": {}}'
    assert len(requests) == 3
    assert bodies[0]["response_format"]["type"] == "json_schema"
    assert bodies[1]["response_format"] == {"type": "json_object"}
    assert "response_format" not in bodies[2]


def test_429_retries_then_succeeds() -> None:
    """429 触发退避重试后成功。"""
    statuses = [429, 200]

    def handler(request: httpx.Request) -> httpx.Response:
        status = statuses.pop(0)
        if status == 200:
            return httpx.Response(200, json=_ok_body())
        return httpx.Response(429, json={"error": "rate limited"})

    client, requests, sleeps = _make_client(handler)
    response = client.chat(_MESSAGES)
    assert response.content == '{"verdict": {}}'
    assert len(requests) == 2
    assert sleeps == [1.0]


def test_5xx_retries_exhausted() -> None:
    """5xx 重试耗尽后抛出 LlmError，并按指数退避等待。"""
    client, requests, sleeps = _make_client(
        lambda request: httpx.Response(500, text="server error"),
        max_retries=3,
    )
    with pytest.raises(LlmError) as excinfo:
        client.chat(_MESSAGES)
    assert excinfo.value.status_code == 500
    assert "500" in str(excinfo.value)
    assert len(requests) == 4
    assert sleeps == [1.0, 2.0, 4.0]


def test_429_exhausted_raises() -> None:
    """429 重试耗尽同样抛出 LlmError。"""
    client, requests, sleeps = _make_client(
        lambda request: httpx.Response(429, text="slow down"),
        max_retries=1,
    )
    with pytest.raises(LlmError) as excinfo:
        client.chat(_MESSAGES)
    assert excinfo.value.status_code == 429
    assert len(requests) == 2
    assert sleeps == [1.0]


def test_401_fails_immediately_and_redacts_key() -> None:
    """401 立即失败，不重试，错误消息不含 api_key。"""
    body = {"error": f"invalid api key {_API_KEY}"}
    client, requests, sleeps = _make_client(
        lambda request: httpx.Response(401, json=body)
    )
    with pytest.raises(LlmError) as excinfo:
        client.chat(_MESSAGES)
    assert excinfo.value.status_code == 401
    assert _API_KEY not in str(excinfo.value)
    assert "***" in str(excinfo.value)
    assert len(requests) == 1
    assert sleeps == []


def test_timeout_retries_then_succeeds() -> None:
    """超时异常触发重试后成功。"""
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            raise httpx.ReadTimeout("timed out", request=request)
        return httpx.Response(200, json=_ok_body())

    client, requests, sleeps = _make_client(handler)
    response = client.chat(_MESSAGES)
    assert response.content == '{"verdict": {}}'
    assert len(requests) == 2
    assert sleeps == [1.0]


def test_timeout_exhausted_raises_without_leaking_key() -> None:
    """超时重试耗尽抛出 LlmError，错误消息脱敏。"""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout(f"timeout {_API_KEY}", request=request)

    client, requests, sleeps = _make_client(handler, max_retries=1)
    with pytest.raises(LlmError) as excinfo:
        client.chat(_MESSAGES)
    assert excinfo.value.status_code is None
    assert _API_KEY not in str(excinfo.value)
    assert len(requests) == 2
    assert sleeps == [1.0]


def test_malformed_json_response_raises() -> None:
    """响应体不是 JSON 抛出 LlmError。"""
    client, _, _ = _make_client(
        lambda request: httpx.Response(200, text="not-json")
    )
    with pytest.raises(LlmError):
        client.chat(_MESSAGES)


def test_missing_choices_raises() -> None:
    """缺少 choices 或 choices 为空抛出 LlmError。"""
    for body in ({"model": "m"}, {"choices": []}, {"choices": [{}]}):
        client, _, _ = _make_client(
            lambda request, body=body: httpx.Response(200, json=body)
        )
        with pytest.raises(LlmError):
            client.chat(_MESSAGES)


def test_blank_content_raises() -> None:
    """message.content 为空字符串或缺失抛出 LlmError。"""
    for content in ("", "   "):
        client, _, _ = _make_client(
            lambda request, content=content: httpx.Response(
                200, json=_ok_body(content)
            )
        )
        with pytest.raises(LlmError):
            client.chat(_MESSAGES)
    client, _, _ = _make_client(
        lambda request: httpx.Response(
            200, json={"choices": [{"message": {"role": "assistant"}}]}
        )
    )
    with pytest.raises(LlmError):
        client.chat(_MESSAGES)


def test_missing_usage_and_model_defaults() -> None:
    """缺少 usage 时计数为 0，缺少 model 时为 None。"""
    client, _, _ = _make_client(
        lambda request: httpx.Response(200, json=_ok_body(model=None))
    )
    response = client.chat(_MESSAGES)
    assert response.usage.prompt_tokens == 0
    assert response.usage.completion_tokens == 0
    assert response.model is None


@pytest.mark.parametrize(
    "base_url",
    [
        "https://api.example.com/v1",
        "https://api.example.com/v1/",
        "https://api.example.com/v1///",
    ],
)
def test_base_url_trailing_slash_variants(base_url: str) -> None:
    """base_url 带或不带尾斜杠都拼出同一 URL。"""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=_ok_body())

    client = LlmClient(
        base_url,
        _API_KEY,
        _MODEL,
        transport=httpx.MockTransport(handler),
        sleep=lambda seconds: None,
    )
    client.chat(_MESSAGES)
    assert str(requests[0].url) == "https://api.example.com/v1/chat/completions"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"base_url": "", "api_key": "k", "model": "m"},
        {"base_url": "   ", "api_key": "k", "model": "m"},
        {"base_url": "https://x", "api_key": "", "model": "m"},
        {"base_url": "https://x", "api_key": "k", "model": "  "},
    ],
)
def test_constructor_rejects_empty_fields(kwargs: dict[str, str]) -> None:
    """base_url / api_key / model 任一为空抛出 ValueError。"""
    with pytest.raises(ValueError):
        LlmClient(**kwargs)


def test_multimodal_content_parts_passthrough() -> None:
    """Messages 的 content 可为 parts 数组（text + image_url）。"""
    messages: list[dict[str, Any]] = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "看图"},
                {
                    "type": "image_url",
                    "image_url": {
                        "url": "data:image/png;base64,AAAA",
                    },
                },
            ],
        }
    ]
    client, requests, _ = _make_client(
        lambda request: httpx.Response(200, json=_ok_body())
    )
    client.chat(messages)
    payload = _json_body(requests[0])
    assert payload["messages"] == messages
    assert "max_tokens" not in payload


def test_max_tokens_included_only_when_given() -> None:
    """max_tokens 仅显式给出时传入请求体。"""
    client, requests, _ = _make_client(
        lambda request: httpx.Response(200, json=_ok_body())
    )
    client.chat(_MESSAGES, max_tokens=3000)
    assert _json_body(requests[0])["max_tokens"] == 3000
    client.chat(_MESSAGES, max_tokens=0)
    assert "max_tokens" not in _json_body(requests[1])


def test_finish_length_empty_retries_once_with_larger_budget() -> None:
    """finish=length 且正文为空时增大 max_tokens 重试一次成功。"""
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = _json_body(request)
        bodies.append(payload)
        if len(bodies) == 1:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {"role": "assistant", "content": ""},
                            "finish_reason": "length",
                        }
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 700},
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "{}"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 50},
            },
        )

    client, requests, sleeps = _make_client(handler)
    response = client.chat(_MESSAGES)
    assert response.content == "{}"
    assert response.finish_reason == "stop"
    assert len(requests) == 2
    assert "max_tokens" not in bodies[0]
    assert bodies[1]["max_tokens"] >= 3000
    assert sleeps == []


def test_finish_length_empty_with_explicit_max_tokens_raises_once() -> None:
    """显式传入 max_tokens 且空正文 finish=length 时不自动翻倍重试。"""
    body = {
        "choices": [
            {
                "message": {"role": "assistant", "content": "   "},
                "finish_reason": "length",
            }
        ]
    }
    client, requests, _ = _make_client(
        lambda request: httpx.Response(200, json=body)
    )
    with pytest.raises(LlmError):
        client.chat(_MESSAGES, max_tokens=3000)
    assert len(requests) == 1
    assert _json_body(requests[0])["max_tokens"] == 3000


def test_finish_length_with_content_is_accepted() -> None:
    """finish=length 但有正文时正常返回，不触发重试。"""
    body = {
        "choices": [
            {
                "message": {"role": "assistant", "content": "部分正文"},
                "finish_reason": "length",
            }
        ]
    }
    client, requests, _ = _make_client(
        lambda request: httpx.Response(200, json=body)
    )
    response = client.chat(_MESSAGES)
    assert response.content == "部分正文"
    assert response.finish_reason == "length"
    assert len(requests) == 1
