"""OpenAI 兼容 ``/chat/completions`` 客户端。

支持 ``response_format`` 自动降级（json_schema → json_object → 不传）、
网络/429/5xx 指数退避重试，以及可注入的 ``httpx`` transport 与 ``sleep``
以便离线测试。
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from paper_ethical_reviewer.llm.schema import review_response_format

_ERROR_BODY_LIMIT = 300
_BACKOFF_CAP_S = 30
_LENGTH_RETRY_MIN_TOKENS = 6000
_IMAGE_ERROR_HINTS = (
    "image",
    "vision",
    "multimodal",
    "图像",
    "视觉",
    "图片",
)


def _is_image_rejection_response(response: httpx.Response) -> bool:
    """判断 400/422 响应是否更像图像输入被拒而非 JSON 模式不支持。

    Args:
        response: HTTP 响应。

    Returns:
        响应体含图像相关错误词且未提及 response_format 时为 True。
    """
    text = " ".join(response.text.lower().split())
    if "response_format" in text:
        return False
    return any(hint in text for hint in _IMAGE_ERROR_HINTS)


Message = Mapping[str, Any]
ContentPart = Mapping[str, Any]
ResponseFormatMode = Literal["json_schema", "json_object", "none"]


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


class LlmLengthExhaustedError(LlmError):
    """生成预算耗尽：``finish_reason=length`` 且正文为空。"""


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
        finish_reason: ``choices[0].finish_reason``，缺失时为 None。
    """

    content: str
    usage: LlmUsage
    model: str | None = None
    finish_reason: str | None = None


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
        self._response_format_mode: ResponseFormatMode = "json_schema"

    @property
    def model(self) -> str:
        """返回客户端使用的模型名。

        Returns:
            模型名。
        """
        return self._model

    @property
    def reasoning_effort(self) -> str:
        """返回客户端使用的思考强度（可能为空）。

        Returns:
            思考强度字符串。
        """
        return self._reasoning_effort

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
        messages: Sequence[Message],
        *,
        response_format_json: bool,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        """构造请求体。

        Args:
            messages: 消息序列（content 可为字符串或多模态 parts 数组）。
            response_format_json: 是否尝试启用 JSON 输出模式。
            max_tokens: 可选生成长度上限；None 时不传（服务端默认）。

        Returns:
            可直接 JSON 序列化的请求体字典。
        """
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [dict(message) for message in messages],
        }
        if self._reasoning_effort:
            payload["reasoning_effort"] = self._reasoning_effort
        if max_tokens is not None and max_tokens > 0:
            payload["max_tokens"] = max_tokens
        if response_format_json:
            if self._response_format_mode == "json_schema":
                payload["response_format"] = review_response_format()
            elif self._response_format_mode == "json_object":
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
        finish_raw = first.get("finish_reason") if first is not None else None
        finish = finish_raw if isinstance(finish_raw, str) else None
        if not isinstance(content, str) or not content.strip():
            if finish == "length":
                raise LlmLengthExhaustedError(
                    "LLM 生成预算耗尽（finish_reason=length）且正文为空",
                    status_code=response.status_code,
                )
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
            finish_reason=finish,
        )

    def chat(
        self,
        messages: Sequence[Message],
        *,
        response_format_json: bool = True,
        max_tokens: int | None = None,
    ) -> LlmResponse:
        """发起一次 chat completions 调用。

        Args:
            messages: OpenAI 格式消息序列；content 可为字符串或多模态
                parts 数组（``text`` 与 ``image_url``）。
            response_format_json: 是否启用结构化输出；按 json_schema →
                json_object → 不传 的顺序降级，400/422 拒绝时本客户端后续
                调用维持降级后的模式。
            max_tokens: 可选生成长度上限；默认 None 不传（服务端默认），
                不得设置过小上限（推理 token 计入 completion）。

        Returns:
            解析后的响应。

        Raises:
            LlmError: 网络错误重试耗尽、HTTP 错误或响应格式异常。
        """
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        explicit_max_tokens = max_tokens is not None and max_tokens > 0
        attempt = 0
        length_retried = False
        with httpx.Client(
            timeout=self._timeout_s,
            transport=self._transport,
        ) as http:
            while True:
                payload = self._build_payload(
                    messages,
                    response_format_json=response_format_json,
                    max_tokens=max_tokens,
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
                if (
                    status in (400, 422)
                    and "response_format" in payload
                    and not _is_image_rejection_response(response)
                ):
                    if self._response_format_mode == "json_schema":
                        self._response_format_mode = "json_object"
                    else:
                        self._response_format_mode = "none"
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
                try:
                    return self._parse_response(response)
                except LlmLengthExhaustedError:
                    if length_retried or explicit_max_tokens:
                        raise
                    length_retried = True
                    max_tokens = max(
                        _LENGTH_RETRY_MIN_TOKENS,
                        (max_tokens or 0) * 2,
                    )
