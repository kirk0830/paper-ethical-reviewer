"""OpenAI 兼容 ``/chat/completions`` 客户端。

支持 ``response_format={"type": "json_object"}`` 的自动降级、网络/429/5xx
指数退避重试，以及可注入的 ``httpx`` transport 与 ``sleep`` 以便离线测试。
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import httpx

_ERROR_BODY_LIMIT = 300
_BACKOFF_CAP_S = 30


class LlmError(RuntimeError):
    """LLM 调用失败（网络、HTTP 状态码或响应格式异常）。"""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        """初始化错误。

        Args:
            message: 错误描述，不得包含 api_key。
            status_code: HTTP 状态码；非 HTTP 错误时为 None。
        """
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class LlmUsage:
    """单次调用的 token 用量。

    Attributes:
        prompt_tokens: 输入 token 数。
        completion_tokens: 输出 token 数。
    """

    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass(frozen=True)
class LlmResponse:
    """单次 chat 调用的成功响应。

    Attributes:
        content: ``choices[0].message.content`` 原始文本。
        usage: token 用量，缺省字段记为 0。
        model: 响应中的模型名，缺失时为 None。
    """

    content: str
    usage: LlmUsage
    model: str | None = None


def _as_int(value: Any) -> int:
    """将 token 计数字段安全转换为非负整数。

    Args:
        value: 响应中的原始字段值。

    Returns:
        合法非负整数原样返回，其余情况返回 0。
    """
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return 0


class LlmClient:
    """OpenAI 兼容的 chat completions 客户端。"""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        reasoning_effort: str = "",
        timeout_s: float = 600.0,
        max_retries: int = 3,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """初始化客户端。

        Args:
            base_url: 服务基地址，如 ``"https://api.example.com/v1"``。
            api_key: Bearer 凭据。
            model: 模型名。
            reasoning_effort: 非空时才在请求体中传递。
            timeout_s: 单次 HTTP 请求超时秒数。
            max_retries: 最大重试次数（总尝试次数为 1 + max_retries）。
            transport: 可选 ``httpx`` transport，测试时传入 MockTransport。
            sleep: 退避等待函数，测试时可注入记录型函数。

        Raises:
            ValueError: base_url、api_key、model 任一为空。
        """
        if not isinstance(base_url, str) or not base_url.strip():
            raise ValueError("base_url 不能为空")
        if not isinstance(api_key, str) or not api_key.strip():
            raise ValueError("api_key 不能为空")
        if not isinstance(model, str) or not model.strip():
            raise ValueError("model 不能为空")
        self._url = base_url.strip().rstrip("/") + "/chat/completions"
        self._api_key = api_key.strip()
        self._model = model.strip()
        self._reasoning_effort = reasoning_effort.strip()
        self._timeout_s = timeout_s
        self._max_retries = max_retries
        self._transport = transport
        self._sleep = sleep
        self._json_mode_supported = True

    def _redact(self, text: str) -> str:
        """去除文本中的 api_key。

        Args:
            text: 原始文本。

        Returns:
            将 api_key 替换为 ``***`` 后的文本。
        """
        if not self._api_key:
            return text
        return text.replace(self._api_key, "***")

    def _body_summary(self, response: httpx.Response) -> str:
        """生成响应体摘要，已脱敏并截断。

        Args:
            response: HTTP 响应。

        Returns:
            长度受限的单行摘要。
        """
        text = " ".join(response.text.split())
        return self._redact(text[:_ERROR_BODY_LIMIT])

    def _build_payload(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        response_format_json: bool,
    ) -> dict[str, Any]:
        """构造请求体。

        Args:
            messages: 消息序列。
            response_format_json: 是否尝试启用 JSON 输出模式。

        Returns:
            可直接 JSON 序列化的请求体字典。
        """
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [dict(message) for message in messages],
        }
        if self._reasoning_effort:
            payload["reasoning_effort"] = self._reasoning_effort
        if response_format_json and self._json_mode_supported:
            payload["response_format"] = {"type": "json_object"}
        return payload

    def _parse_response(self, response: httpx.Response) -> LlmResponse:
        """解析成功响应。

        Args:
            response: HTTP 2xx 响应。

        Returns:
            解析后的 LlmResponse。

        Raises:
            LlmError: 响应不是合法 JSON、缺少 choices 或 content 为空。
        """
        try:
            data = response.json()
        except ValueError as exc:
            raise LlmError(
                f"LLM 响应不是合法 JSON：{exc}",
                status_code=response.status_code,
            ) from exc
        if not isinstance(data, dict):
            raise LlmError(
                "LLM 响应不是 JSON 对象",
                status_code=response.status_code,
            )
        choices = data.get("choices")
        first: dict[str, Any] | None = None
        if (
            isinstance(choices, list)
            and choices
            and isinstance(choices[0], dict)
        ):
            first = choices[0]
        message = first.get("message") if first is not None else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise LlmError(
                "LLM 响应缺少非空的 choices[0].message.content",
                status_code=response.status_code,
            )
        usage_raw = data.get("usage")
        usage = LlmUsage()
        if isinstance(usage_raw, dict):
            usage = LlmUsage(
                prompt_tokens=_as_int(usage_raw.get("prompt_tokens")),
                completion_tokens=_as_int(usage_raw.get("completion_tokens")),
            )
        model = data.get("model")
        return LlmResponse(
            content=content,
            usage=usage,
            model=model if isinstance(model, str) else None,
        )

    def chat(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        response_format_json: bool = True,
    ) -> LlmResponse:
        """发起一次 chat completions 调用。

        Args:
            messages: OpenAI 格式消息序列。
            response_format_json: 是否先尝试 ``{"type": "json_object"}``；
                若服务端以 400/422 拒绝，则本客户端后续调用不再传该字段。

        Returns:
            解析后的响应。

        Raises:
            LlmError: 网络错误重试耗尽、HTTP 错误或响应格式异常。
        """
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        attempt = 0
        with httpx.Client(
            timeout=self._timeout_s,
            transport=self._transport,
        ) as http:
            while True:
                payload = self._build_payload(
                    messages,
                    response_format_json=response_format_json,
                )
                try:
                    response = http.post(
                        self._url,
                        headers=headers,
                        json=payload,
                    )
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    if attempt < self._max_retries:
                        self._sleep(min(2**attempt, _BACKOFF_CAP_S))
                        attempt += 1
                        continue
                    detail = self._redact(f"{type(exc).__name__}: {exc}")
                    raise LlmError(
                        f"LLM 请求失败（网络错误）：{detail}"
                    ) from exc
                status = response.status_code
                if status in (400, 422) and "response_format" in payload:
                    self._json_mode_supported = False
                    continue
                if status == 429 or status >= 500:
                    if attempt < self._max_retries:
                        self._sleep(min(2**attempt, _BACKOFF_CAP_S))
                        attempt += 1
                        continue
                    raise LlmError(
                        f"LLM 请求失败：HTTP {status}："
                        f"{self._body_summary(response)}",
                        status_code=status,
                    )
                if not 200 <= status < 300:
                    raise LlmError(
                        f"LLM 请求失败：HTTP {status}："
                        f"{self._body_summary(response)}",
                        status_code=status,
                    )
                return self._parse_response(response)
