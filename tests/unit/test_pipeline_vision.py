"""pipeline 拒图回退判定单元测试。"""

from __future__ import annotations

from paper_ethical_reviewer.llm.client import LlmError
from paper_ethical_reviewer.pipeline import (
    _vision_fallback_limitation,
    is_vision_rejection,
)


def test_is_vision_rejection_statuses_400_413() -> None:
    """HTTP 413 直接视为拒图；400 需含图像关键词且无上下文/格式词。"""
    assert not is_vision_rejection(LlmError("bad request", status_code=400))
    assert is_vision_rejection(
        LlmError("image_url unsupported", status_code=400)
    )
    assert is_vision_rejection(LlmError("payload too large", status_code=413))
    assert not is_vision_rejection(
        LlmError("context length exceeded", status_code=400)
    )
    assert not is_vision_rejection(
        LlmError("image with response_format invalid", status_code=400)
    )


def test_is_vision_rejection_by_message_hints() -> None:
    """无状态码或 415/422 时按图像+不支持特征判定。"""
    assert is_vision_rejection(
        LlmError("model does not support image input", status_code=422)
    )
    assert is_vision_rejection(
        LlmError("vision not supported", status_code=415)
    )
    assert is_vision_rejection(LlmError("image_url unsupported"))


def test_is_vision_rejection_rejects_other_errors() -> None:
    """认证、限流、服务端与普通网络错误不误判为拒图。"""
    assert not is_vision_rejection(LlmError("unauthorized", status_code=401))
    assert not is_vision_rejection(LlmError("rate limited", status_code=429))
    assert not is_vision_rejection(LlmError("server error", status_code=500))
    assert not is_vision_rejection(LlmError("response_format invalid"))
    assert not is_vision_rejection(
        LlmError("invalid response_format", status_code=422)
    )
    assert not is_vision_rejection(LlmError("network timeout"))


def test_vision_fallback_limitation_records_status_and_reason() -> None:
    """回退 limitations 说明包含状态码、原因与纯文本回退。"""
    message = _vision_fallback_limitation(
        LlmError("The image data is invalid", status_code=400)
    )
    assert "HTTP 400" in message
    assert "The image data is invalid" in message
    assert "纯文本" in message
    assert "图像视觉核查未执行" in message
    no_status = _vision_fallback_limitation(LlmError("vision unsupported"))
    assert "无状态码" in no_status
