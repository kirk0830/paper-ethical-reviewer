"""应用配置的加载、保存与修改。

配置以 TOML 保存，不包含任何密钥字段；密钥由 credentials 模块管理。
"""

from __future__ import annotations

import os
import tempfile
import tomllib
from pathlib import Path
from typing import Any, Literal

import platformdirs
import tomli_w
from pydantic import BaseModel, ConfigDict, Field, ValidationError

APP_NAME = "paper-ethical-reviewer"
DEFAULT_CONTEXT_WINDOW = 128000
DEFAULT_SEED_BUDGET = 100000
DEFAULT_TIME_BUDGET_S = 600
DEFAULT_VISION_MAX_PAGES = 4

_STR_KEYS = frozenset(
    {
        "llm.base_url",
        "llm.model",
        "llm.reasoning_effort",
        "paths.output_dir",
        "paths.cache_dir",
    }
)
_INT_KEYS = frozenset(
    {
        "llm.context_window",
        "llm.timeout_s",
        "llm.max_retries",
        "forensics.seed_budget",
        "forensics.time_budget_s",
    }
)
_FORENSICS_STR_KEYS = frozenset(
    {
        "forensics.vision.base_url",
        "forensics.vision.model",
    }
)
_BOOL_TRUE_VALUES = frozenset({"true", "1"})
_BOOL_FALSE_VALUES = frozenset({"false", "0"})
_OCR_MODE_VALUES = frozenset({"auto", "always", "local"})
_VISION_DPI_VALUES = frozenset({100, 150, 200})
_VISION_MAX_IMAGES = 10
_CLOUD_PROVIDER_VALUES = frozenset({"mineru", "paddleocr"})
_FALLBACK_PROVIDER_VALUES = frozenset({"", "mineru", "paddleocr"})
_SECRET_HINT = "密钥请用 config set-key 保存。"


class ConfigError(ValueError):
    """配置读取、校验或修改失败。"""


class _Section(BaseModel):
    """配置子表基类：忽略未知键以保持向前兼容。"""

    model_config = ConfigDict(extra="ignore")


class LlmConfig(_Section):
    """LLM 调用相关配置。

    ``max_tokens`` 为 0 表示未设置（首次调用不传该参数，跟随服务端默认）。
    """

    base_url: str = ""
    model: str = ""
    reasoning_effort: str = ""
    context_window: int = DEFAULT_CONTEXT_WINDOW
    timeout_s: int = 600
    max_retries: int = 3
    max_tokens: int = Field(default=0, ge=0)


class OcrConfig(_Section):
    """PDF 文本化（OCR）相关配置。"""

    mode: Literal["auto", "always", "local"] = "auto"
    cloud_provider: Literal["mineru", "paddleocr"] = "mineru"
    fallback_provider: str = "paddleocr"


class PathsConfig(_Section):
    """输出与缓存路径配置。"""

    output_dir: str = "reports"
    cache_dir: str = ""


class ForensicsVisionConfig(_Section):
    """取证视觉端点配置（密钥走凭据管理器，不写入配置）。"""

    base_url: str = ""
    model: str = ""
    max_pages: int = Field(default=DEFAULT_VISION_MAX_PAGES, gt=0)


class ForensicsConfig(_Section):
    """seed 重放取证 stage 配置（默认关闭）。"""

    enabled: bool = False
    seed_budget: int = Field(default=DEFAULT_SEED_BUDGET, gt=0)
    time_budget_s: int = Field(default=DEFAULT_TIME_BUDGET_S, gt=0)
    vision: ForensicsVisionConfig = Field(default_factory=ForensicsVisionConfig)


class VisionConfig(_Section):
    """主审查多模态（页面渲染图像）配置。"""

    enabled: bool = True
    dpi: Literal[100, 150, 200] = 150
    max_images_per_request: int = Field(default=8, ge=1, le=10)


class AppConfig(BaseModel):
    """应用顶层配置。"""

    model_config = ConfigDict(extra="ignore")

    llm: LlmConfig = Field(default_factory=LlmConfig)
    ocr: OcrConfig = Field(default_factory=OcrConfig)
    paths: PathsConfig = Field(default_factory=PathsConfig)
    forensics: ForensicsConfig = Field(default_factory=ForensicsConfig)
    vision: VisionConfig = Field(default_factory=VisionConfig)


def default_config_path() -> Path:
    """返回默认配置文件路径。

    Returns:
        平台用户配置目录下的 ``config.toml`` 路径。
    """
    base = platformdirs.user_config_dir(APP_NAME)
    return Path(base) / "config.toml"


def default_cache_root() -> Path:
    """返回默认缓存根目录。

    Returns:
        平台用户缓存目录下的 ``cache`` 目录路径。
    """
    base = platformdirs.user_cache_dir(APP_NAME)
    return Path(base) / "cache"


def effective_cache_root(cfg: AppConfig) -> Path:
    """计算实际生效的缓存根目录。

    Args:
        cfg: 应用配置。

    Returns:
        ``cfg.paths.cache_dir`` 非空时使用它，否则使用默认缓存根目录。
    """
    if cfg.paths.cache_dir:
        return Path(cfg.paths.cache_dir)
    return default_cache_root()


def load_config(path: Path | None = None) -> AppConfig:
    """加载配置文件。

    Args:
        path: 配置文件路径；为 None 时使用默认配置路径。

    Returns:
        解析后的配置；文件不存在时返回全默认配置。

    Raises:
        ConfigError: TOML 解析失败或字段类型/取值校验失败。
    """
    target = path if path is not None else default_config_path()
    if not target.exists():
        return AppConfig()
    try:
        data = tomllib.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"无法解析配置文件 {target}: {exc}") from exc
    try:
        return AppConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(f"配置文件 {target} 字段非法: {exc}") from exc


def save_config(cfg: AppConfig, path: Path | None = None) -> Path:
    """保存配置：先写临时文件，再原子替换目标文件。

    Args:
        cfg: 待保存配置。
        path: 目标路径；为 None 时使用默认配置路径。

    Returns:
        实际写入的配置文件路径。

    Raises:
        ConfigError: 写入失败。
    """
    target = path if path is not None else default_config_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        content = tomli_w.dumps(cfg.model_dump())
        fd, tmp_name = tempfile.mkstemp(
            dir=str(target.parent),
            prefix=target.name + ".",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(content)
            os.replace(tmp_name, target)
        except BaseException:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
    except OSError as exc:
        raise ConfigError(f"无法写入配置文件 {target}: {exc}") from exc
    return target


def _parse_positive_int(key: str, value: str) -> int:
    """将字符串解析为正整数，失败时抛出 ConfigError。"""
    try:
        number = int(value.strip())
    except ValueError as exc:
        raise ConfigError(f"{key} 必须为正整数，收到: {value!r}") from exc
    if number <= 0:
        raise ConfigError(f"{key} 必须为正整数，收到: {value!r}")
    return number


def _parse_bool(key: str, value: str) -> bool:
    """将字符串解析为布尔值（true/false/1/0 大小写不敏感）。

    Args:
        key: 配置键名，用于错误信息。
        value: 字符串形式的取值。

    Returns:
        解析得到的布尔值。

    Raises:
        ConfigError: 取值不是 true/false/1/0。
    """
    normalized = value.strip().lower()
    if normalized in _BOOL_TRUE_VALUES:
        return True
    if normalized in _BOOL_FALSE_VALUES:
        return False
    raise ConfigError(
        f"{key} 仅允许 true|false|1|0，收到: {value!r}",
    )


def set_value(cfg: AppConfig, dotted_key: str, value: str) -> AppConfig:
    """设置单个配置项并返回新配置。

    Args:
        cfg: 原始配置（不被修改）。
        dotted_key: 点分键名，例如 ``llm.model``。
        value: 字符串形式的取值。

    Returns:
        应用改动后的新配置对象。

    Raises:
        ConfigError: 键不可写、取值非法或密钥类键被拒绝。
    """
    data: dict[str, Any] = cfg.model_dump()
    if dotted_key in _STR_KEYS:
        section, field = dotted_key.split(".")
        data[section][field] = value
    elif dotted_key in _INT_KEYS:
        section, field = dotted_key.split(".")
        data[section][field] = _parse_positive_int(dotted_key, value)
    elif dotted_key == "llm.max_tokens":
        data["llm"]["max_tokens"] = (
            _parse_positive_int(dotted_key, value) if value.strip() else 0
        )
    elif dotted_key in _FORENSICS_STR_KEYS:
        _, section, field = dotted_key.split(".")
        data["forensics"][section][field] = value
    elif dotted_key == "forensics.enabled":
        data["forensics"]["enabled"] = _parse_bool(dotted_key, value)
    elif dotted_key == "forensics.vision.max_pages":
        data["forensics"]["vision"]["max_pages"] = _parse_positive_int(
            dotted_key, value
        )
    elif dotted_key == "vision.enabled":
        data["vision"]["enabled"] = _parse_bool(dotted_key, value)
    elif dotted_key == "vision.dpi":
        number = _parse_positive_int(dotted_key, value)
        if number not in _VISION_DPI_VALUES:
            raise ConfigError(f"vision.dpi 仅允许 100|150|200，收到: {value!r}")
        data["vision"]["dpi"] = number
    elif dotted_key == "vision.max_images_per_request":
        number = _parse_positive_int(dotted_key, value)
        if number > _VISION_MAX_IMAGES:
            raise ConfigError(
                f"vision.max_images_per_request 仅允许 1~"
                f"{_VISION_MAX_IMAGES}，收到: {value!r}"
            )
        data["vision"]["max_images_per_request"] = number
    elif dotted_key == "ocr.mode":
        if value not in _OCR_MODE_VALUES:
            raise ConfigError(
                f"ocr.mode 仅允许 auto|always|local，收到: {value!r}"
            )
        data["ocr"]["mode"] = value
    elif dotted_key == "ocr.cloud_provider":
        if value not in _CLOUD_PROVIDER_VALUES:
            raise ConfigError(
                f"ocr.cloud_provider 仅允许 mineru|paddleocr，收到: {value!r}"
            )
        data["ocr"]["cloud_provider"] = value
    elif dotted_key == "ocr.fallback_provider":
        if value not in _FALLBACK_PROVIDER_VALUES:
            raise ConfigError(
                "ocr.fallback_provider 仅允许空字符串|mineru|paddleocr，"
                f"收到: {value!r}"
            )
        data["ocr"]["fallback_provider"] = value
    else:
        raise ConfigError(f"不可写的配置项 {dotted_key!r}；{_SECRET_HINT}")
    try:
        return AppConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(f"配置项 {dotted_key} 取值非法: {exc}") from exc
