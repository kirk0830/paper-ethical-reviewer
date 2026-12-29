"""会话环境变量覆盖层单元测试。"""

from __future__ import annotations

import pytest

from paper_ethical_reviewer.config import AppConfig
from paper_ethical_reviewer.env_overrides import (
    ENV_LLM_API_KEY,
    ENV_LLM_BASE_URL,
    ENV_LLM_MODEL,
    ENV_LLM_REASONING_EFFORT,
    apply_env_overrides,
    llm_api_key_from_env,
)


def _base_cfg() -> AppConfig:
    """构造带初始 LLM 取值的配置。"""
    return AppConfig(
        llm={
            "base_url": "https://cfg.example/v1",
            "model": "cfg-model",
            "reasoning_effort": "low",
        }
    )


@pytest.mark.parametrize(
    ("env_name", "field", "value"),
    [
        (ENV_LLM_BASE_URL, "base_url", "https://env.example/v1"),
        (ENV_LLM_MODEL, "model", "env-model"),
        (ENV_LLM_REASONING_EFFORT, "reasoning_effort", "high"),
    ],
)
def test_apply_env_overrides_each_field(
    env_name: str,
    field: str,
    value: str,
) -> None:
    """三个字段分别可被对应环境变量覆盖。"""
    cfg = _base_cfg()
    updated = apply_env_overrides(cfg, {env_name: value})
    assert getattr(updated.llm, field) == value
    other_fields = {
        "base_url",
        "model",
        "reasoning_effort",
    } - {field}
    for name in other_fields:
        assert getattr(updated.llm, name) == getattr(cfg.llm, name)


def test_apply_env_overrides_all_fields_and_strip() -> None:
    """同时设置四个变量时覆盖三个字段并去除首尾空白。"""
    cfg = _base_cfg()
    updated = apply_env_overrides(
        cfg,
        {
            ENV_LLM_BASE_URL: "  https://env.example/v1  ",
            ENV_LLM_MODEL: " env-model\n",
            ENV_LLM_REASONING_EFFORT: "\tmedium ",
            ENV_LLM_API_KEY: "sk-env",
        },
    )
    assert updated.llm.base_url == "https://env.example/v1"
    assert updated.llm.model == "env-model"
    assert updated.llm.reasoning_effort == "medium"


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_apply_env_overrides_blank_ignored(raw: str) -> None:
    """空串或纯空白环境变量不覆盖配置。"""
    cfg = _base_cfg()
    updated = apply_env_overrides(
        cfg,
        {
            ENV_LLM_BASE_URL: raw,
            ENV_LLM_MODEL: raw,
            ENV_LLM_REASONING_EFFORT: raw,
        },
    )
    assert updated.llm.base_url == cfg.llm.base_url
    assert updated.llm.model == cfg.llm.model
    assert updated.llm.reasoning_effort == cfg.llm.reasoning_effort


def test_apply_env_overrides_returns_new_object(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """返回新对象且不修改入参。"""
    cfg = _base_cfg()
    updated = apply_env_overrides(cfg, {})
    assert updated is not cfg
    assert updated.llm is not cfg.llm
    assert updated.model_dump() == cfg.model_dump()

    updated = apply_env_overrides(
        cfg,
        {ENV_LLM_BASE_URL: "https://env.example/v1"},
    )
    assert updated is not cfg
    assert cfg.llm.base_url == "https://cfg.example/v1"
    assert updated.llm.base_url == "https://env.example/v1"

    monkeypatch.setenv(ENV_LLM_BASE_URL, "https://os.example/v1")
    updated = apply_env_overrides(cfg)
    assert updated is not cfg
    assert updated.llm.base_url == "https://os.example/v1"
    assert cfg.llm.base_url == "https://cfg.example/v1"


def test_apply_env_overrides_env_none_reads_os_environ(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证 env 为 None 时读取 os.environ。"""
    monkeypatch.setenv(ENV_LLM_MODEL, "os-model")
    monkeypatch.setenv(ENV_LLM_REASONING_EFFORT, "xhigh")
    updated = apply_env_overrides(_base_cfg())
    assert updated.llm.model == "os-model"
    assert updated.llm.reasoning_effort == "xhigh"
    assert updated.llm.base_url == "https://cfg.example/v1"


def test_llm_api_key_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """读取 API Key：有值去空白，空值或缺失返回 None。"""
    assert llm_api_key_from_env({}) is None
    assert llm_api_key_from_env({ENV_LLM_API_KEY: ""}) is None
    assert llm_api_key_from_env({ENV_LLM_API_KEY: "   "}) is None
    assert llm_api_key_from_env({ENV_LLM_API_KEY: " sk-env "}) == "sk-env"

    monkeypatch.setenv(ENV_LLM_API_KEY, "sk-os")
    assert llm_api_key_from_env() == "sk-os"
    monkeypatch.setenv(ENV_LLM_API_KEY, "   ")
    assert llm_api_key_from_env() is None
    monkeypatch.delenv(ENV_LLM_API_KEY)
    assert llm_api_key_from_env() is None
