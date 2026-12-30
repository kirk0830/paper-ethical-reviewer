"""会话环境变量覆盖层单元测试。"""

from __future__ import annotations

import pytest

from paper_ethical_reviewer.config import AppConfig
from paper_ethical_reviewer.env_overrides import (
    ENV_FORENSICS_ENABLED,
    ENV_FORENSICS_VISION_BASE_URL,
    ENV_FORENSICS_VISION_MODEL,
    ENV_LLM_API_KEY,
    ENV_LLM_BASE_URL,
    ENV_LLM_CONTEXT_WINDOW,
    ENV_LLM_MAX_TOKENS,
    ENV_LLM_MODEL,
    ENV_LLM_REASONING_EFFORT,
    ENV_OCR_CLOUD_PROVIDER,
    ENV_OCR_FALLBACK_PROVIDER,
    ENV_OCR_MINERU_TOKEN,
    ENV_OCR_MODE,
    ENV_OCR_PADDLEOCR_API_KEY,
    ENV_OCR_PADDLEOCR_MODEL,
    ENV_OCR_PADDLEOCR_URL,
    apply_env_overrides,
    llm_api_key_from_env,
    ocr_mineru_token_from_env,
    ocr_paddleocr_api_key_from_env,
    ocr_paddleocr_model_from_env,
    ocr_paddleocr_url_from_env,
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


def test_apply_env_overrides_context_window_positive_int() -> None:
    """合法正整数覆盖 llm.context_window（去除首尾空白）。"""
    cfg = _base_cfg()
    updated = apply_env_overrides(cfg, {ENV_LLM_CONTEXT_WINDOW: " 400000 "})
    assert updated.llm.context_window == 400000
    assert cfg.llm.context_window == 128000

    updated = apply_env_overrides(cfg, {ENV_LLM_CONTEXT_WINDOW: "1000000"})
    assert updated.llm.context_window == 1000000


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_apply_env_overrides_context_window_blank_keeps_value(raw: str) -> None:
    """空串或纯空白环境变量保留原 context_window。"""
    cfg = _base_cfg()
    updated = apply_env_overrides(cfg, {ENV_LLM_CONTEXT_WINDOW: raw})
    assert updated.llm.context_window == cfg.llm.context_window


def test_apply_env_overrides_context_window_missing_keeps_value() -> None:
    """缺失该环境变量时保留原 context_window。"""
    cfg = _base_cfg()
    updated = apply_env_overrides(cfg, {})
    assert updated.llm.context_window == cfg.llm.context_window


@pytest.mark.parametrize("raw", ["abc", "0", "-5", "12.5", "1e6"])
def test_apply_env_overrides_context_window_invalid_keeps_value(
    raw: str,
) -> None:
    """非法或非正整数值保留原 context_window 且不抛错。"""
    cfg = _base_cfg()
    updated = apply_env_overrides(cfg, {ENV_LLM_CONTEXT_WINDOW: raw})
    assert updated.llm.context_window == cfg.llm.context_window


def test_apply_env_overrides_context_window_with_other_fields() -> None:
    """上下文窗口覆盖可与字符串字段覆盖共存。"""
    cfg = _base_cfg()
    updated = apply_env_overrides(
        cfg,
        {
            ENV_LLM_BASE_URL: "https://env.example/v1",
            ENV_LLM_MODEL: "env-model",
            ENV_LLM_REASONING_EFFORT: "high",
            ENV_LLM_CONTEXT_WINDOW: "200000",
        },
    )
    assert updated.llm.base_url == "https://env.example/v1"
    assert updated.llm.model == "env-model"
    assert updated.llm.reasoning_effort == "high"
    assert updated.llm.context_window == 200000


def _ocr_cfg() -> AppConfig:
    """构造带初始 OCR 取值的配置。"""
    return AppConfig(
        ocr={
            "mode": "local",
            "cloud_provider": "paddleocr",
            "fallback_provider": "mineru",
        }
    )


@pytest.mark.parametrize(
    ("env_name", "field", "value"),
    [
        (ENV_OCR_MODE, "mode", "always"),
        (ENV_OCR_CLOUD_PROVIDER, "cloud_provider", "mineru"),
        (ENV_OCR_FALLBACK_PROVIDER, "fallback_provider", "paddleocr"),
    ],
)
def test_apply_env_overrides_ocr_each_field(
    env_name: str,
    field: str,
    value: str,
) -> None:
    """OCR 模式/主备字段分别可被对应环境变量覆盖。"""
    cfg = _ocr_cfg()
    updated = apply_env_overrides(cfg, {env_name: value})
    assert getattr(updated.ocr, field) == value
    assert cfg.ocr.mode == "local"
    assert cfg.ocr.cloud_provider == "paddleocr"
    assert cfg.ocr.fallback_provider == "mineru"


def test_apply_env_overrides_ocr_fallback_none_disables() -> None:
    """Fallback 环境变量为 none 时禁用降级（空串）。"""
    updated = apply_env_overrides(
        _ocr_cfg(),
        {ENV_OCR_FALLBACK_PROVIDER: " none "},
    )
    assert updated.ocr.fallback_provider == ""


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_apply_env_overrides_ocr_blank_ignored(raw: str) -> None:
    """OCR 环境变量为空或纯空白时保留原值。"""
    cfg = _ocr_cfg()
    updated = apply_env_overrides(
        cfg,
        {
            ENV_OCR_MODE: raw,
            ENV_OCR_CLOUD_PROVIDER: raw,
            ENV_OCR_FALLBACK_PROVIDER: raw,
        },
    )
    assert updated.ocr.mode == cfg.ocr.mode
    assert updated.ocr.cloud_provider == cfg.ocr.cloud_provider
    assert updated.ocr.fallback_provider == cfg.ocr.fallback_provider


@pytest.mark.parametrize("raw", ["bogus", "AUTO", "cloud"])
def test_apply_env_overrides_ocr_invalid_ignored(raw: str) -> None:
    """非法 mode/provider 忽略并保留原值（不抛错）。"""
    cfg = _ocr_cfg()
    updated = apply_env_overrides(
        cfg,
        {
            ENV_OCR_MODE: raw,
            ENV_OCR_CLOUD_PROVIDER: raw,
            ENV_OCR_FALLBACK_PROVIDER: raw,
        },
    )
    assert updated.ocr.mode == "local"
    assert updated.ocr.cloud_provider == "paddleocr"
    assert updated.ocr.fallback_provider == "mineru"


def test_apply_env_overrides_ocr_with_llm_fields() -> None:
    """LLM 与 OCR 覆盖可同时生效，凭据由独立函数读取。"""
    updated = apply_env_overrides(
        _ocr_cfg(),
        {
            ENV_LLM_MODEL: "env-model",
            ENV_OCR_MODE: "always",
            ENV_OCR_CLOUD_PROVIDER: "mineru",
            ENV_OCR_FALLBACK_PROVIDER: "none",
            ENV_OCR_MINERU_TOKEN: " tok-env ",
            ENV_OCR_PADDLEOCR_API_KEY: " key-env ",
            ENV_OCR_PADDLEOCR_URL: " https://example.invalid/jobs ",
            ENV_OCR_PADDLEOCR_MODEL: " ocr-model-env ",
        },
    )
    assert updated.llm.model == "env-model"
    assert updated.ocr.mode == "always"
    assert updated.ocr.cloud_provider == "mineru"
    assert updated.ocr.fallback_provider == ""


def test_ocr_credential_and_setting_helpers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OCR 凭据与地址/模型辅助函数去空白，空值返回 None。"""
    env = {
        ENV_OCR_MINERU_TOKEN: " tok ",
        ENV_OCR_PADDLEOCR_API_KEY: " key ",
        ENV_OCR_PADDLEOCR_URL: " https://example.invalid/jobs ",
        ENV_OCR_PADDLEOCR_MODEL: " model-x ",
    }
    assert ocr_mineru_token_from_env(env) == "tok"
    assert ocr_paddleocr_api_key_from_env(env) == "key"
    assert ocr_paddleocr_url_from_env(env) == "https://example.invalid/jobs"
    assert ocr_paddleocr_model_from_env(env) == "model-x"

    blank = {name: "  " for name in env}
    assert ocr_mineru_token_from_env(blank) is None
    assert ocr_paddleocr_api_key_from_env(blank) is None
    assert ocr_paddleocr_url_from_env(blank) is None
    assert ocr_paddleocr_model_from_env(blank) is None

    monkeypatch.setenv(ENV_OCR_MINERU_TOKEN, " os-tok ")
    monkeypatch.setenv(ENV_OCR_PADDLEOCR_API_KEY, "os-key")
    monkeypatch.setenv(ENV_OCR_PADDLEOCR_URL, "https://os.example/jobs")
    monkeypatch.setenv(ENV_OCR_PADDLEOCR_MODEL, "os-model")
    assert ocr_mineru_token_from_env() == "os-tok"
    assert ocr_paddleocr_api_key_from_env() == "os-key"
    assert ocr_paddleocr_url_from_env() == "https://os.example/jobs"
    assert ocr_paddleocr_model_from_env() == "os-model"


def _forensics_cfg() -> AppConfig:
    """构造带初始取证取值的配置。"""
    return AppConfig(
        forensics={
            "enabled": False,
            "vision": {
                "base_url": "https://cfg-vision.example/v1",
                "model": "cfg-vlm",
            },
        }
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("true", True),
        ("TRUE", True),
        (" True ", True),
        ("1", True),
        ("false", False),
        ("FALSE", False),
        ("0", False),
        (" 0 ", False),
    ],
)
def test_apply_env_overrides_forensics_enabled(
    raw: str, expected: bool
) -> None:
    """PAPER_REVIEW_FORENSICS_ENABLED 解析布尔值并覆盖。"""
    cfg = _forensics_cfg()
    updated = apply_env_overrides(cfg, {ENV_FORENSICS_ENABLED: raw})
    assert updated.forensics.enabled is expected
    assert cfg.forensics.enabled is False


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_apply_env_overrides_forensics_enabled_blank_keeps(raw: str) -> None:
    """空或纯空白环境变量保留原 enabled。"""
    cfg = _forensics_cfg()
    updated = apply_env_overrides(cfg, {ENV_FORENSICS_ENABLED: raw})
    assert updated.forensics.enabled is cfg.forensics.enabled


@pytest.mark.parametrize("raw", ["yes", "no", "on", "2", "bogus"])
def test_apply_env_overrides_forensics_enabled_invalid_keeps(
    raw: str,
) -> None:
    """非法布尔取值忽略并保留原值（不抛错）。"""
    cfg = _forensics_cfg()
    updated = apply_env_overrides(cfg, {ENV_FORENSICS_ENABLED: raw})
    assert updated.forensics.enabled is False


def test_apply_env_overrides_forensics_missing_keeps() -> None:
    """缺失环境变量时保留取证配置原值。"""
    cfg = _forensics_cfg()
    updated = apply_env_overrides(cfg, {})
    assert updated.forensics.model_dump() == cfg.forensics.model_dump()


def test_apply_env_overrides_forensics_vision_fields() -> None:
    """视觉端点的 base_url/model 被覆盖并去除空白。"""
    cfg = _forensics_cfg()
    updated = apply_env_overrides(
        cfg,
        {
            ENV_FORENSICS_VISION_BASE_URL: "  https://v.example/v1  ",
            ENV_FORENSICS_VISION_MODEL: " vlm-env\n",
        },
    )
    assert updated.forensics.vision.base_url == "https://v.example/v1"
    assert updated.forensics.vision.model == "vlm-env"
    assert cfg.forensics.vision.base_url == "https://cfg-vision.example/v1"
    assert cfg.forensics.vision.model == "cfg-vlm"


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_apply_env_overrides_forensics_vision_blank_keeps(raw: str) -> None:
    """视觉端点环境变量为空或纯空白时保留原值。"""
    cfg = _forensics_cfg()
    updated = apply_env_overrides(
        cfg,
        {
            ENV_FORENSICS_VISION_BASE_URL: raw,
            ENV_FORENSICS_VISION_MODEL: raw,
        },
    )
    assert updated.forensics.vision.base_url == cfg.forensics.vision.base_url
    assert updated.forensics.vision.model == cfg.forensics.vision.model


def test_apply_env_overrides_forensics_with_llm_fields() -> None:
    """取证与 LLM 覆盖可同时生效，且不修改入参。"""
    cfg = _base_cfg()
    cfg.forensics.enabled = False
    updated = apply_env_overrides(
        cfg,
        {
            ENV_LLM_MODEL: "env-model",
            ENV_FORENSICS_ENABLED: "true",
            ENV_FORENSICS_VISION_BASE_URL: "https://v.example/v1",
            ENV_FORENSICS_VISION_MODEL: "vlm",
        },
    )
    assert updated.llm.model == "env-model"
    assert updated.forensics.enabled is True
    assert updated.forensics.vision.base_url == "https://v.example/v1"
    assert updated.forensics.vision.model == "vlm"
    assert cfg.forensics.enabled is False
    assert cfg.forensics.vision.model == ""


def _vision_cfg() -> AppConfig:
    """构造带初始视觉取值的配置。"""
    return AppConfig(
        vision={"enabled": False, "dpi": 100, "max_images_per_request": 6}
    )


def test_apply_env_overrides_vision_enabled_and_dpi() -> None:
    """PAPER_REVIEW_VISION_ENABLED/DPI 覆盖视觉配置并去空白。"""
    from paper_ethical_reviewer.env_overrides import (
        ENV_VISION_DPI,
        ENV_VISION_ENABLED,
    )

    cfg = _vision_cfg()
    updated = apply_env_overrides(
        cfg,
        {ENV_VISION_ENABLED: " true ", ENV_VISION_DPI: " 150 "},
    )
    assert updated.vision.enabled is True
    assert updated.vision.dpi == 150
    assert cfg.vision.enabled is False
    assert cfg.vision.dpi == 100
    off = apply_env_overrides(cfg, {ENV_VISION_ENABLED: "0"})
    assert off.vision.enabled is False


@pytest.mark.parametrize("raw", ["", "   ", "yes", "2", "bogus"])
def test_apply_env_overrides_vision_enabled_invalid_keeps(raw: str) -> None:
    """非法视觉开关取值忽略并保留原值。"""
    from paper_ethical_reviewer.env_overrides import ENV_VISION_ENABLED

    updated = apply_env_overrides(_vision_cfg(), {ENV_VISION_ENABLED: raw})
    assert updated.vision.enabled is False


@pytest.mark.parametrize("raw", ["", "  ", "72", "300", "abc", "150.0"])
def test_apply_env_overrides_vision_dpi_invalid_keeps(raw: str) -> None:
    """非法/非白名单 DPI 忽略并保留原值。"""
    from paper_ethical_reviewer.env_overrides import ENV_VISION_DPI

    updated = apply_env_overrides(_vision_cfg(), {ENV_VISION_DPI: raw})
    assert updated.vision.dpi == 100


def test_apply_env_overrides_max_tokens_positive_int() -> None:
    """合法正整数覆盖 llm.max_tokens（去除首尾空白）。"""
    cfg = _base_cfg()
    updated = apply_env_overrides(cfg, {ENV_LLM_MAX_TOKENS: " 16000 "})
    assert updated.llm.max_tokens == 16000
    assert cfg.llm.max_tokens == 0


def test_apply_env_overrides_max_tokens_overrides_config_value() -> None:
    """环境变量覆盖配置中的 max_tokens 且不影响其他字段。"""
    cfg = AppConfig(llm={"model": "cfg-model", "max_tokens": 6000})
    updated = apply_env_overrides(cfg, {ENV_LLM_MAX_TOKENS: "32000"})
    assert updated.llm.max_tokens == 32000
    assert updated.llm.model == "cfg-model"
    assert cfg.llm.max_tokens == 6000


@pytest.mark.parametrize("raw", ["", "   ", "abc", "0", "-5", "12.5"])
def test_apply_env_overrides_max_tokens_invalid_keeps_value(raw: str) -> None:
    """空串、非法或非正整数值保留原 max_tokens 且不抛错。"""
    cfg = AppConfig(llm={"max_tokens": 6000})
    updated = apply_env_overrides(cfg, {ENV_LLM_MAX_TOKENS: raw})
    assert updated.llm.max_tokens == 6000


def test_apply_env_overrides_max_tokens_missing_keeps_value() -> None:
    """缺失该环境变量时保留原 max_tokens。"""
    cfg = AppConfig(llm={"max_tokens": 6000})
    updated = apply_env_overrides(cfg, {})
    assert updated.llm.max_tokens == 6000
