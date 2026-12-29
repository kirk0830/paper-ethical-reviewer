"""系统凭据管理器中的密钥读写，支持环境变量兜底。"""

from __future__ import annotations

import os

import keyring

SERVICE_NAME = "paper-ethical-reviewer"
SECRET_ENV_VARS: dict[str, tuple[str, ...]] = {
    "llm.api_key": ("OPENAI_API_KEY", "PARATERA_QIAO_API"),
    "ocr.mineru.token": ("MINERU_API_TOKEN", "MINERU_API_KEY"),
    "ocr.paddleocr.api_key": ("PADDLEOCR_API_KEY", "PADDLE_OCR_API"),
}


class CredentialError(RuntimeError):
    """凭据读取、写入或删除失败。"""


def _validate_name(name: str) -> None:
    """校验密钥名是否合法，非法时抛出 CredentialError。"""
    if name not in SECRET_ENV_VARS:
        valid = ", ".join(SECRET_ENV_VARS)
        raise CredentialError(f"非法密钥名 {name!r}；可选: {valid}")


def get_secret(name: str) -> str | None:
    """读取密钥：优先系统凭据管理器，未配置时回退到环境变量。

    Args:
        name: 密钥名（须为 ``SECRET_ENV_VARS`` 中的键）。

    Returns:
        密钥值；均未配置或为空字符串时返回 None。

    Raises:
        CredentialError: 密钥名非法或凭据管理器访问失败。
    """
    _validate_name(name)
    try:
        stored = keyring.get_password(SERVICE_NAME, name)
    except Exception as exc:
        raise CredentialError(f"读取凭据 {name} 失败: {exc}") from exc
    if stored:
        return stored
    for env_var in SECRET_ENV_VARS[name]:
        env_value = os.environ.get(env_var, "")
        if env_value:
            return env_value
    return None


def set_secret(name: str, value: str) -> None:
    """将密钥写入系统凭据管理器。

    Args:
        name: 密钥名。
        value: 密钥值。

    Raises:
        CredentialError: 密钥名非法或凭据管理器写入失败。
    """
    _validate_name(name)
    try:
        keyring.set_password(SERVICE_NAME, name, value)
    except Exception as exc:
        raise CredentialError(f"写入凭据 {name} 失败: {exc}") from exc


def delete_secret(name: str) -> None:
    """从系统凭据管理器删除密钥。

    Args:
        name: 密钥名。

    Raises:
        CredentialError: 密钥名非法或凭据管理器删除失败。
    """
    _validate_name(name)
    try:
        keyring.delete_password(SERVICE_NAME, name)
    except Exception as exc:
        raise CredentialError(f"删除凭据 {name} 失败: {exc}") from exc
