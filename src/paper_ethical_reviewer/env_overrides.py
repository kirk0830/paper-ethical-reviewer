"""会话环境变量覆盖层：供桌面壳在不落盘的前提下注入 LLM 配置。"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from paper_ethical_reviewer.config import AppConfig

ENV_LLM_BASE_URL = "PAPER_REVIEW_LLM_BASE_URL"
ENV_LLM_API_KEY = "PAPER_REVIEW_LLM_API_KEY"
ENV_LLM_MODEL = "PAPER_REVIEW_LLM_MODEL"
ENV_LLM_REASONING_EFFORT = "PAPER_REVIEW_LLM_REASONING_EFFORT"
ENV_LLM_CONTEXT_WINDOW = "PAPER_REVIEW_LLM_CONTEXT_WINDOW"
ENV_LLM_MAX_TOKENS = "PAPER_REVIEW_LLM_MAX_TOKENS"

ENV_CACHE_DIR = "PAPER_REVIEW_CACHE"

ENV_OCR_MODE = "PAPER_REVIEW_OCR_MODE"
ENV_OCR_CLOUD_PROVIDER = "PAPER_REVIEW_OCR_CLOUD_PROVIDER"
ENV_OCR_FALLBACK_PROVIDER = "PAPER_REVIEW_OCR_FALLBACK_PROVIDER"
ENV_OCR_MINERU_TOKEN = "PAPER_REVIEW_OCR_MINERU_TOKEN"
ENV_OCR_PADDLEOCR_API_KEY = "PAPER_REVIEW_OCR_PADDLEOCR_API_KEY"
ENV_OCR_PADDLEOCR_URL = "PAPER_REVIEW_OCR_PADDLEOCR_URL"
ENV_OCR_PADDLEOCR_MODEL = "PAPER_REVIEW_OCR_PADDLEOCR_MODEL"

ENV_VISION_ENABLED = "PAPER_REVIEW_VISION_ENABLED"
ENV_VISION_DPI = "PAPER_REVIEW_VISION_DPI"

ENV_FORENSICS_ENABLED = "PAPER_REVIEW_FORENSICS_ENABLED"
ENV_FORENSICS_VISION_BASE_URL = "PAPER_REVIEW_FORENSICS_VISION_BASE_URL"
ENV_FORENSICS_VISION_MODEL = "PAPER_REVIEW_FORENSICS_VISION_MODEL"

_LLM_ENV_FIELDS: tuple[tuple[str, str], ...] = (
    ("base_url", ENV_LLM_BASE_URL),
    ("model", ENV_LLM_MODEL),
    ("reasoning_effort", ENV_LLM_REASONING_EFFORT),
)
_OCR_MODES = frozenset({"auto", "always", "local"})
_CLOUD_PROVIDERS = frozenset({"mineru", "paddleocr"})
_FALLBACK_PROVIDERS = frozenset({"mineru", "paddleocr"})
_FALLBACK_DISABLED = "none"
_VISION_DPIS = frozenset({100, 150, 200})
_BOOL_TRUE = frozenset({"true", "1"})
_BOOL_FALSE = frozenset({"false", "0"})


def _non_empty(env: Mapping[str, str], name: str) -> str | None:
    """读取环境变量并去除首尾空白。

    Args:
        env: 环境变量映射。
        name: 环境变量名。

    Returns:
        去空白后的非空值；缺失、空串或纯空白时为 None。
    """
    value = env.get(name, "")
    stripped = value.strip()
    return stripped if stripped else None


def _bool(env: Mapping[str, str], name: str) -> bool | None:
    """读取环境变量并解析为布尔值（true/false/1/0 大小写不敏感）。

    Args:
        env: 环境变量映射。
        name: 环境变量名。

    Returns:
        解析得到的布尔值；缺失、空串或非法取值时为 None。
    """
    value = _non_empty(env, name)
    if value is None:
        return None
    lowered = value.lower()
    if lowered in _BOOL_TRUE:
        return True
    if lowered in _BOOL_FALSE:
        return False
    return None


def _positive_int(env: Mapping[str, str], name: str) -> int | None:
    """读取环境变量并解析为正整数。

    Args:
        env: 环境变量映射。
        name: 环境变量名。

    Returns:
        解析得到的正整数；缺失、空串、非法整数或非正数时为 None。
    """
    value = _non_empty(env, name)
    if value is None:
        return None
    try:
        number = int(value)
    except ValueError:
        return None
    return number if number > 0 else None


def apply_env_overrides(
    cfg: AppConfig,
    env: Mapping[str, str] | None = None,
) -> AppConfig:
    """返回应用了会话环境变量覆盖的新配置（不修改入参）。

    Args:
        cfg: 原始应用配置。
        env: 环境变量映射；None 时读取 ``os.environ``。

    Returns:
        覆盖后的新 AppConfig；对应环境变量为空或纯空白时保留原值。
    """
    source = os.environ if env is None else env
    data = cfg.model_dump()
    for field_name, env_name in _LLM_ENV_FIELDS:
        value = _non_empty(source, env_name)
        if value is not None:
            data["llm"][field_name] = value
    context_window = _positive_int(source, ENV_LLM_CONTEXT_WINDOW)
    if context_window is not None:
        data["llm"]["context_window"] = context_window
    max_tokens = _positive_int(source, ENV_LLM_MAX_TOKENS)
    if max_tokens is not None:
        data["llm"]["max_tokens"] = max_tokens
    _apply_ocr_overrides(data["ocr"], source)
    _apply_forensics_overrides(data["forensics"], source)
    _apply_vision_overrides(data["vision"], source)
    cache_dir = _non_empty(source, ENV_CACHE_DIR)
    if cache_dir is not None:
        data["paths"]["cache_dir"] = cache_dir
    return AppConfig.model_validate(data)


def _apply_ocr_overrides(
    ocr: dict[str, object],
    env: Mapping[str, str],
) -> None:
    """将 OCR 会话环境变量写入配置字典（就地修改）。

    Args:
        ocr: ``AppConfig.ocr`` 对应的配置字典。
        env: 环境变量映射。
    """
    mode = _non_empty(env, ENV_OCR_MODE)
    if mode in _OCR_MODES:
        ocr["mode"] = mode
    provider = _non_empty(env, ENV_OCR_CLOUD_PROVIDER)
    if provider in _CLOUD_PROVIDERS:
        ocr["cloud_provider"] = provider
    fallback = _non_empty(env, ENV_OCR_FALLBACK_PROVIDER)
    if fallback == _FALLBACK_DISABLED:
        ocr["fallback_provider"] = ""
    elif fallback in _FALLBACK_PROVIDERS:
        ocr["fallback_provider"] = fallback


def _apply_forensics_overrides(
    forensics: dict[str, Any],
    env: Mapping[str, str],
) -> None:
    """将取证会话环境变量写入配置字典（就地修改）。

    Args:
        forensics: ``AppConfig.forensics`` 对应的配置字典。
        env: 环境变量映射。
    """
    enabled = _bool(env, ENV_FORENSICS_ENABLED)
    if enabled is not None:
        forensics["enabled"] = enabled
    vision: dict[str, Any] = forensics["vision"]
    base_url = _non_empty(env, ENV_FORENSICS_VISION_BASE_URL)
    if base_url is not None:
        vision["base_url"] = base_url
    model = _non_empty(env, ENV_FORENSICS_VISION_MODEL)
    if model is not None:
        vision["model"] = model


def _apply_vision_overrides(
    vision: dict[str, Any],
    env: Mapping[str, str],
) -> None:
    """将主审查视觉会话环境变量写入配置字典（就地修改）。

    Args:
        vision: ``AppConfig.vision`` 对应的配置字典。
        env: 环境变量映射。
    """
    enabled = _bool(env, ENV_VISION_ENABLED)
    if enabled is not None:
        vision["enabled"] = enabled
    dpi = _positive_int(env, ENV_VISION_DPI)
    if dpi in _VISION_DPIS:
        vision["dpi"] = dpi


def llm_api_key_from_env(env: Mapping[str, str] | None = None) -> str | None:
    """读取会话环境变量中的 LLM API Key。

    Args:
        env: 环境变量映射；None 时读取 ``os.environ``。

    Returns:
        去空白后的非空 API Key；缺失、空串或纯空白时为 None。
    """
    source = os.environ if env is None else env
    return _non_empty(source, ENV_LLM_API_KEY)


def ocr_mineru_token_from_env(
    env: Mapping[str, str] | None = None,
) -> str | None:
    """读取会话环境变量中的 OCR MinerU token。

    Args:
        env: 环境变量映射；None 时读取 ``os.environ``。

    Returns:
        去空白后的非空 token；缺失、空串或纯空白时为 None。
    """
    source = os.environ if env is None else env
    return _non_empty(source, ENV_OCR_MINERU_TOKEN)


def ocr_paddleocr_api_key_from_env(
    env: Mapping[str, str] | None = None,
) -> str | None:
    """读取会话环境变量中的 OCR PaddleOCR API Key。

    Args:
        env: 环境变量映射；None 时读取 ``os.environ``。

    Returns:
        去空白后的非空 API Key；缺失、空串或纯空白时为 None。
    """
    source = os.environ if env is None else env
    return _non_empty(source, ENV_OCR_PADDLEOCR_API_KEY)


def ocr_paddleocr_url_from_env(
    env: Mapping[str, str] | None = None,
) -> str | None:
    """读取会话环境变量中的 OCR PaddleOCR 地址覆盖。

    Args:
        env: 环境变量映射；None 时读取 ``os.environ``。

    Returns:
        去空白后的非空地址；缺失、空串或纯空白时为 None。
    """
    source = os.environ if env is None else env
    return _non_empty(source, ENV_OCR_PADDLEOCR_URL)


def ocr_paddleocr_model_from_env(
    env: Mapping[str, str] | None = None,
) -> str | None:
    """读取会话环境变量中的 OCR PaddleOCR 模型覆盖。

    Args:
        env: 环境变量映射；None 时读取 ``os.environ``。

    Returns:
        去空白后的非空模型名；缺失、空串或纯空白时为 None。
    """
    source = os.environ if env is None else env
    return _non_empty(source, ENV_OCR_PADDLEOCR_MODEL)
