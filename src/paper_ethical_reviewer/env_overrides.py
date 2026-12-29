"""会话环境变量覆盖层：供桌面壳在不落盘的前提下注入 LLM 配置。"""

from __future__ import annotations

import os
from collections.abc import Mapping

from paper_ethical_reviewer.config import AppConfig

ENV_LLM_BASE_URL = "PAPER_REVIEW_LLM_BASE_URL"
ENV_LLM_API_KEY = "PAPER_REVIEW_LLM_API_KEY"
ENV_LLM_MODEL = "PAPER_REVIEW_LLM_MODEL"
ENV_LLM_REASONING_EFFORT = "PAPER_REVIEW_LLM_REASONING_EFFORT"

_LLM_ENV_FIELDS: tuple[tuple[str, str], ...] = (
    ("base_url", ENV_LLM_BASE_URL),
    ("model", ENV_LLM_MODEL),
    ("reasoning_effort", ENV_LLM_REASONING_EFFORT),
)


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
    return AppConfig.model_validate(data)


def llm_api_key_from_env(env: Mapping[str, str] | None = None) -> str | None:
    """读取会话环境变量中的 LLM API Key。

    Args:
        env: 环境变量映射；None 时读取 ``os.environ``。

    Returns:
        去空白后的非空 API Key；缺失、空串或纯空白时为 None。
    """
    source = os.environ if env is None else env
    return _non_empty(source, ENV_LLM_API_KEY)
