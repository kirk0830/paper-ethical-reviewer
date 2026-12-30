"""config 模块单元测试。"""

import tomllib
from pathlib import Path

import platformdirs
import pytest

from paper_ethical_reviewer.config import (
    APP_NAME,
    DEFAULT_CONTEXT_WINDOW,
    AppConfig,
    ConfigError,
    ForensicsConfig,
    ForensicsVisionConfig,
    VisionConfig,
    default_cache_root,
    default_config_path,
    effective_cache_root,
    load_config,
    save_config,
    set_value,
)


def test_default_values() -> None:
    """默认配置字段取值符合契约。"""
    cfg = AppConfig()
    assert cfg.llm.base_url == ""
    assert cfg.llm.model == ""
    assert cfg.llm.reasoning_effort == ""
    assert cfg.llm.context_window == DEFAULT_CONTEXT_WINDOW == 128000
    assert cfg.llm.timeout_s == 600
    assert cfg.llm.max_retries == 3
    assert cfg.ocr.mode == "auto"
    assert cfg.ocr.cloud_provider == "mineru"
    assert cfg.ocr.fallback_provider == "paddleocr"
    assert cfg.paths.output_dir == "reports"
    assert cfg.paths.cache_dir == ""
    assert cfg.forensics.enabled is False
    assert cfg.forensics.seed_budget == 100000
    assert cfg.forensics.time_budget_s == 600
    assert cfg.forensics.vision.base_url == ""
    assert cfg.forensics.vision.model == ""


def test_default_paths() -> None:
    """默认配置路径与缓存根目录基于 platformdirs。"""
    config_path = default_config_path()
    assert (
        config_path
        == Path(platformdirs.user_config_dir(APP_NAME)) / "config.toml"
    )
    cache_root = default_cache_root()
    assert cache_root == Path(platformdirs.user_cache_dir(APP_NAME)) / "cache"


def test_effective_cache_root(tmp_path: Path) -> None:
    """缓存目录为空时回退默认值，非空时使用配置值。"""
    cfg = AppConfig()
    assert effective_cache_root(cfg) == default_cache_root()
    custom = str(tmp_path / "mycache")
    cfg = set_value(cfg, "paths.cache_dir", custom)
    assert effective_cache_root(cfg) == Path(custom)


def test_load_missing_file_returns_defaults(tmp_path: Path) -> None:
    """配置文件不存在时返回全默认配置。"""
    cfg = load_config(tmp_path / "missing.toml")
    assert cfg == AppConfig()


def test_load_invalid_toml_raises(tmp_path: Path) -> None:
    """TOML 语法错误抛出 ConfigError。"""
    path = tmp_path / "bad.toml"
    path.write_text("[llm\nmodel = 'x'\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


def test_load_invalid_field_type_raises(tmp_path: Path) -> None:
    """字段类型不符时抛出 ConfigError。"""
    path = tmp_path / "bad.toml"
    path.write_text('[llm]\ncontext_window = "not-an-int"\n', encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


def test_load_invalid_enum_raises(tmp_path: Path) -> None:
    """非法枚举值抛出 ConfigError。"""
    path = tmp_path / "bad.toml"
    path.write_text('[ocr]\nmode = "bogus"\n', encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


def test_load_ignores_unknown_keys_and_fills_defaults(
    tmp_path: Path,
) -> None:
    """未知键被忽略，缺失子表按默认值填充。"""
    path = tmp_path / "partial.toml"
    path.write_text(
        '[llm]\nmodel = "gpt-x"\nfuture_key = 1\n',
        encoding="utf-8",
    )
    cfg = load_config(path)
    assert cfg.llm.model == "gpt-x"
    assert cfg.llm.timeout_s == 600
    assert cfg.ocr.mode == "auto"
    assert cfg.paths.output_dir == "reports"


def test_save_load_round_trip(tmp_path: Path) -> None:
    """保存后可无损读回，并自动建父目录。"""
    path = tmp_path / "nested" / "dir" / "config.toml"
    cfg = AppConfig()
    cfg = set_value(cfg, "llm.base_url", "https://example.test/v1")
    cfg = set_value(cfg, "llm.model", "demo-model")
    cfg = set_value(cfg, "llm.context_window", "64000")
    cfg = set_value(cfg, "ocr.mode", "always")
    saved = save_config(cfg, path)
    assert saved == path
    assert path.exists()
    assert load_config(path) == cfg


def test_save_config_default_path(tmp_path: Path, monkeypatch) -> None:
    """未显式指定路径时写入默认配置路径。"""
    target = tmp_path / "default" / "config.toml"
    monkeypatch.setattr(
        "paper_ethical_reviewer.config.default_config_path",
        lambda: target,
    )
    result = save_config(AppConfig())
    assert result == target
    assert target.exists()


def test_set_value_string_keys() -> None:
    """字符串键可任意取值（含空字符串）。"""
    cfg = AppConfig()
    cfg = set_value(cfg, "llm.base_url", "http://localhost:8000")
    cfg = set_value(cfg, "llm.model", "m1")
    cfg = set_value(cfg, "llm.reasoning_effort", "high")
    cfg = set_value(cfg, "paths.output_dir", "out")
    cfg = set_value(cfg, "paths.cache_dir", "cache-dir")
    assert cfg.llm.base_url == "http://localhost:8000"
    assert cfg.llm.model == "m1"
    assert cfg.llm.reasoning_effort == "high"
    assert cfg.paths.output_dir == "out"
    assert cfg.paths.cache_dir == "cache-dir"
    cfg = set_value(cfg, "llm.reasoning_effort", "")
    assert cfg.llm.reasoning_effort == ""


def test_set_value_int_keys() -> None:
    """整数键完成字符串到正整数转换。"""
    cfg = AppConfig()
    cfg = set_value(cfg, "llm.context_window", "32000")
    cfg = set_value(cfg, "llm.timeout_s", "120")
    cfg = set_value(cfg, "llm.max_retries", "5")
    assert cfg.llm.context_window == 32000
    assert cfg.llm.timeout_s == 120
    assert cfg.llm.max_retries == 5


@pytest.mark.parametrize("bad", ["0", "-1", "abc", "", "1.5"])
def test_set_value_invalid_int_raises(bad: str) -> None:
    """非正整数取值抛出 ConfigError。"""
    with pytest.raises(ConfigError):
        set_value(AppConfig(), "llm.timeout_s", bad)


def test_set_value_does_not_mutate_original() -> None:
    """原配置对象保持不变。"""
    cfg = AppConfig()
    updated = set_value(cfg, "llm.model", "new")
    assert cfg.llm.model == ""
    assert updated.llm.model == "new"


def test_set_value_ocr_enums() -> None:
    """OCR 枚举键合法取值可写入。"""
    cfg = AppConfig()
    cfg = set_value(cfg, "ocr.mode", "local")
    cfg = set_value(cfg, "ocr.mode", "always")
    cfg = set_value(cfg, "ocr.cloud_provider", "paddleocr")
    cfg = set_value(cfg, "ocr.fallback_provider", "mineru")
    cfg = set_value(cfg, "ocr.fallback_provider", "")
    assert cfg.ocr.mode == "always"
    assert cfg.ocr.cloud_provider == "paddleocr"
    assert cfg.ocr.fallback_provider == ""


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("ocr.mode", "fast"),
        ("ocr.mode", ""),
        ("ocr.cloud_provider", "other"),
        ("ocr.cloud_provider", ""),
        ("ocr.fallback_provider", "other"),
    ],
)
def test_set_value_invalid_enum_raises(key: str, value: str) -> None:
    """非法枚举取值抛出 ConfigError。"""
    with pytest.raises(ConfigError):
        set_value(AppConfig(), key, value)


@pytest.mark.parametrize(
    "key",
    ["llm.api_key", "unknown.key", "ocr.mineru.token", "llm", ""],
)
def test_set_value_rejected_keys(key: str) -> None:
    """未知键与密钥类键被拒绝并提示 set-key。"""
    with pytest.raises(ConfigError) as excinfo:
        set_value(AppConfig(), key, "value")
    assert "config set-key" in str(excinfo.value)


def test_config_file_contains_no_secret_fields(tmp_path: Path) -> None:
    """保存的配置文件中不存在密钥字段。"""
    path = tmp_path / "config.toml"
    save_config(AppConfig(), path)
    text = path.read_text(encoding="utf-8")
    assert "api_key" not in text
    data = tomllib.loads(text)
    llm_keys = set(data["llm"])
    assert "max_tokens" in llm_keys
    assert not llm_keys & {"api_key", "token", "secret", "password"}
    assert "mineru" not in data.get("ocr", {})
    assert "paddleocr" not in data.get("ocr", {})


def test_forensics_config_defaults() -> None:
    """ForensicsConfig 默认关闭且预算符合契约。"""
    cfg = ForensicsConfig()
    assert cfg.enabled is False
    assert cfg.seed_budget == 100000
    assert cfg.time_budget_s == 600
    assert isinstance(cfg.vision, ForensicsVisionConfig)
    assert cfg.vision.base_url == ""
    assert cfg.vision.model == ""


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("seed_budget", 0),
        ("seed_budget", -10),
        ("time_budget_s", 0),
        ("time_budget_s", -1),
    ],
)
def test_forensics_config_rejects_non_positive(field: str, value: int) -> None:
    """预算字段非正整数时校验失败。"""
    with pytest.raises(ValueError):
        ForensicsConfig(**{field: value})


def test_load_invalid_forensics_budget_raises(tmp_path: Path) -> None:
    """配置文件中的非正取证预算抛出 ConfigError。"""
    path = tmp_path / "bad.toml"
    path.write_text("[forensics]\nseed_budget = 0\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


def test_set_value_forensics_enabled_bool() -> None:
    """forensics.enabled 接受 true/false/1/0（大小写不敏感）。"""
    cfg = AppConfig()
    for raw in ("true", "TRUE", "True", "1", " 1 "):
        updated = set_value(cfg, "forensics.enabled", raw)
        assert updated.forensics.enabled is True
        assert cfg.forensics.enabled is False
    for raw in ("false", "FALSE", "0", " false "):
        updated = set_value(cfg, "forensics.enabled", raw)
        assert updated.forensics.enabled is False


@pytest.mark.parametrize(
    "bad",
    ["", "   ", "yes", "no", "on", "off", "2", "abc"],
)
def test_set_value_forensics_enabled_invalid_raises(bad: str) -> None:
    """forensics.enabled 非法布尔取值抛出 ConfigError。"""
    with pytest.raises(ConfigError):
        set_value(AppConfig(), "forensics.enabled", bad)


def test_set_value_forensics_int_and_str_keys() -> None:
    """取证预算正整数键与视觉端点字符串键均可写入。"""
    cfg = AppConfig()
    cfg = set_value(cfg, "forensics.seed_budget", "5000")
    cfg = set_value(cfg, "forensics.time_budget_s", " 120 ")
    cfg = set_value(cfg, "forensics.vision.base_url", "https://v.example/v1")
    cfg = set_value(cfg, "forensics.vision.model", "vlm-x")
    assert cfg.forensics.seed_budget == 5000
    assert cfg.forensics.time_budget_s == 120
    assert cfg.forensics.vision.base_url == "https://v.example/v1"
    assert cfg.forensics.vision.model == "vlm-x"
    cfg = set_value(cfg, "forensics.vision.base_url", "")
    assert cfg.forensics.vision.base_url == ""


@pytest.mark.parametrize(
    "key",
    ["forensics.seed_budget", "forensics.time_budget_s"],
)
@pytest.mark.parametrize("bad", ["0", "-1", "abc", "", "1.5"])
def test_set_value_forensics_invalid_int_raises(key: str, bad: str) -> None:
    """取证预算键非正整数取值抛出 ConfigError。"""
    with pytest.raises(ConfigError):
        set_value(AppConfig(), key, bad)


def test_forensics_save_load_round_trip(tmp_path: Path) -> None:
    """取证配置保存后可无损读回。"""
    path = tmp_path / "config.toml"
    cfg = AppConfig()
    cfg = set_value(cfg, "forensics.enabled", "true")
    cfg = set_value(cfg, "forensics.seed_budget", "2048")
    cfg = set_value(cfg, "forensics.time_budget_s", "30")
    cfg = set_value(cfg, "forensics.vision.base_url", "https://v.example")
    cfg = set_value(cfg, "forensics.vision.model", "vlm")
    save_config(cfg, path)
    loaded = load_config(path)
    assert loaded == cfg
    assert loaded.forensics.enabled is True
    assert loaded.forensics.vision.model == "vlm"


def test_vision_config_defaults() -> None:
    """主审查视觉默认开启、DPI 150、单请求 8 图。"""
    cfg = AppConfig()
    assert cfg.vision.enabled is True
    assert cfg.vision.dpi == 150
    assert cfg.vision.max_images_per_request == 8
    assert isinstance(cfg.vision, VisionConfig)


@pytest.mark.parametrize("dpi", [100, 150, 200])
def test_set_value_vision_dpi_whitelist(dpi: int) -> None:
    """vision.dpi 仅接受 100/150/200。"""
    cfg = set_value(AppConfig(), "vision.dpi", str(dpi))
    assert cfg.vision.dpi == dpi


@pytest.mark.parametrize("bad", ["0", "72", "300", "abc", ""])
def test_set_value_vision_dpi_invalid_raises(bad: str) -> None:
    """非法 vision.dpi 取值抛出 ConfigError。"""
    with pytest.raises(ConfigError):
        set_value(AppConfig(), "vision.dpi", bad)


def test_set_value_vision_enabled_and_max_images() -> None:
    """vision.enabled 布尔与 max_images_per_request 1~10 可写入。"""
    cfg = AppConfig()
    assert set_value(cfg, "vision.enabled", "false").vision.enabled is False
    assert set_value(cfg, "vision.enabled", "1").vision.enabled is True
    for value in (1, 8, 10):
        updated = set_value(cfg, "vision.max_images_per_request", str(value))
        assert updated.vision.max_images_per_request == value


@pytest.mark.parametrize("bad", ["0", "11", "-1", "abc", ""])
def test_set_value_vision_max_images_invalid_raises(bad: str) -> None:
    """vision.max_images_per_request 超出 1~10 抛出 ConfigError。"""
    with pytest.raises(ConfigError):
        set_value(AppConfig(), "vision.max_images_per_request", bad)


def test_vision_config_rejects_invalid_loaded_values(tmp_path: Path) -> None:
    """配置文件中非法 dpi 或图像上限加载时抛出 ConfigError。"""
    path = tmp_path / "bad.toml"
    path.write_text("[vision]\ndpi = 300\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)
    path.write_text("[vision]\nmax_images_per_request = 11\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


def test_llm_max_tokens_default_and_set_value() -> None:
    """llm.max_tokens 默认 0（不传），可设为正整数，空串恢复 0。"""
    cfg = AppConfig()
    assert cfg.llm.max_tokens == 0
    updated = set_value(cfg, "llm.max_tokens", "16000")
    assert updated.llm.max_tokens == 16000
    cleared = set_value(updated, "llm.max_tokens", "")
    assert cleared.llm.max_tokens == 0
    assert set_value(updated, "llm.max_tokens", "   ").llm.max_tokens == 0


@pytest.mark.parametrize("bad", ["0", "-1", "abc", "12.5", "1e6"])
def test_set_value_llm_max_tokens_invalid_raises(bad: str) -> None:
    """非法 llm.max_tokens 取值抛出 ConfigError。"""
    with pytest.raises(ConfigError):
        set_value(AppConfig(), "llm.max_tokens", bad)


def test_llm_max_tokens_load_and_validation(tmp_path: Path) -> None:
    """配置文件中的 llm.max_tokens 合法加载、负数加载失败。"""
    path = tmp_path / "cfg.toml"
    path.write_text("[llm]\nmax_tokens = 6000\n", encoding="utf-8")
    assert load_config(path).llm.max_tokens == 6000
    path.write_text("[llm]\nmax_tokens = -1\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)
    path.write_text('[llm]\nmax_tokens = "big"\n', encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


def test_llm_max_tokens_save_load_round_trip(tmp_path: Path) -> None:
    """含 llm.max_tokens 的配置可保存并原样读回。"""
    path = tmp_path / "cfg.toml"
    cfg = set_value(AppConfig(), "llm.max_tokens", "16000")
    save_config(cfg, path)
    loaded = load_config(path)
    assert loaded.llm.max_tokens == 16000
    assert loaded == cfg
