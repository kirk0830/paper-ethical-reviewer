"""credentials 模块单元测试（不访问真实凭据管理器）。"""

import keyring
import pytest

from paper_ethical_reviewer import credentials
from paper_ethical_reviewer.credentials import (
    SECRET_ENV_VARS,
    SERVICE_NAME,
    CredentialError,
    delete_secret,
    get_secret,
    set_secret,
)


@pytest.fixture(autouse=True)
def _clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """清除相关环境变量，避免测试受本机环境影响。"""
    for env_vars in SECRET_ENV_VARS.values():
        for env_var in env_vars:
            monkeypatch.delenv(env_var, raising=False)


def test_constants() -> None:
    """服务名与环境变量兜底链符合契约。"""
    assert SERVICE_NAME == "paper-ethical-reviewer"
    assert SECRET_ENV_VARS == {
        "llm.api_key": ("OPENAI_API_KEY", "PARATERA_QIAO_API"),
        "ocr.mineru.token": ("MINERU_API_TOKEN", "MINERU_API_KEY"),
        "ocr.paddleocr.api_key": ("PADDLEOCR_API_KEY", "PADDLE_OCR_API"),
    }


def test_keyring_takes_priority(monkeypatch: pytest.MonkeyPatch) -> None:
    """凭据管理器有值时优先于环境变量。"""
    calls: list[tuple[str, str]] = []

    def fake_get(service: str, name: str) -> str | None:
        calls.append((service, name))
        return "from-keyring"

    monkeypatch.setattr(keyring, "get_password", fake_get)
    monkeypatch.setenv("OPENAI_API_KEY", "from-env")
    assert get_secret("llm.api_key") == "from-keyring"
    assert calls == [(SERVICE_NAME, "llm.api_key")]


def test_env_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """凭据管理器无值时回退到环境变量。"""
    monkeypatch.setattr(keyring, "get_password", lambda s, n: None)
    monkeypatch.setenv("MINERU_API_TOKEN", "env-token")
    assert get_secret("ocr.mineru.token") == "env-token"


def test_env_fallback_second_choice(monkeypatch: pytest.MonkeyPatch) -> None:
    """首个环境变量未设置时回退到兜底链第二个。"""
    monkeypatch.setattr(keyring, "get_password", lambda s, n: None)
    monkeypatch.setenv("PARATERA_QIAO_API", "qiao-key")
    assert get_secret("llm.api_key") == "qiao-key"
    monkeypatch.setenv("MINERU_API_KEY", "mineru-key")
    assert get_secret("ocr.mineru.token") == "mineru-key"
    monkeypatch.setenv("PADDLE_OCR_API", "paddle-key")
    assert get_secret("ocr.paddleocr.api_key") == "paddle-key"


@pytest.mark.parametrize(
    ("name", "first", "second"),
    [
        ("llm.api_key", "OPENAI_API_KEY", "PARATERA_QIAO_API"),
        ("ocr.mineru.token", "MINERU_API_TOKEN", "MINERU_API_KEY"),
        ("ocr.paddleocr.api_key", "PADDLEOCR_API_KEY", "PADDLE_OCR_API"),
    ],
)
def test_env_chain_order(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    first: str,
    second: str,
) -> None:
    """兜底链按顺序取第一个非空环境变量。"""
    monkeypatch.setattr(keyring, "get_password", lambda s, n: None)
    monkeypatch.setenv(first, "first-value")
    monkeypatch.setenv(second, "second-value")
    assert get_secret(name) == "first-value"
    monkeypatch.setenv(first, "")
    assert get_secret(name) == "second-value"


def test_missing_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """两处都没有时返回 None。"""
    monkeypatch.setattr(keyring, "get_password", lambda s, n: None)
    assert get_secret("ocr.paddleocr.api_key") is None


def test_empty_values_treated_as_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """空字符串视为未配置。"""
    monkeypatch.setattr(keyring, "get_password", lambda s, n: "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    assert get_secret("llm.api_key") is None


def test_keyring_error_wrapped(monkeypatch: pytest.MonkeyPatch) -> None:
    """凭据管理器异常包装为 CredentialError，不静默吞掉。"""

    def boom(service: str, name: str) -> str | None:
        raise RuntimeError("backend down")

    monkeypatch.setattr(keyring, "get_password", boom)
    monkeypatch.setenv("OPENAI_API_KEY", "from-env")
    with pytest.raises(CredentialError):
        get_secret("llm.api_key")


def test_set_secret_calls_keyring(monkeypatch: pytest.MonkeyPatch) -> None:
    """set_secret 以正确参数调用 keyring.set_password。"""
    recorded: list[tuple[str, str, str]] = []

    def fake_set(service: str, name: str, value: str) -> None:
        recorded.append((service, name, value))

    monkeypatch.setattr(keyring, "set_password", fake_set)
    set_secret("llm.api_key", "sk-test")
    assert recorded == [(SERVICE_NAME, "llm.api_key", "sk-test")]


def test_set_secret_error_wrapped(monkeypatch: pytest.MonkeyPatch) -> None:
    """写入失败包装为 CredentialError。"""

    def boom(service: str, name: str, value: str) -> None:
        raise RuntimeError("no backend")

    monkeypatch.setattr(keyring, "set_password", boom)
    with pytest.raises(CredentialError):
        set_secret("llm.api_key", "sk-test")


def test_delete_secret_calls_keyring(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """delete_secret 以正确参数调用 keyring.delete_password。"""
    recorded: list[tuple[str, str]] = []

    def fake_delete(service: str, name: str) -> None:
        recorded.append((service, name))

    monkeypatch.setattr(keyring, "delete_password", fake_delete)
    delete_secret("ocr.mineru.token")
    assert recorded == [(SERVICE_NAME, "ocr.mineru.token")]


def test_delete_secret_error_wrapped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """删除失败包装为 CredentialError。"""

    def boom(service: str, name: str) -> None:
        raise RuntimeError("missing")

    monkeypatch.setattr(keyring, "delete_password", boom)
    with pytest.raises(CredentialError):
        delete_secret("ocr.mineru.token")


@pytest.mark.parametrize("bad_name", ["api_key", "llm.api_key ", "", "unknown"])
def test_invalid_name_raises(
    bad_name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """非法密钥名在三类操作中都抛出 CredentialError。"""

    def fail(*args: object, **kwargs: object) -> None:
        raise AssertionError("不应访问 keyring")

    monkeypatch.setattr(keyring, "get_password", fail)
    monkeypatch.setattr(keyring, "set_password", fail)
    monkeypatch.setattr(keyring, "delete_password", fail)
    with pytest.raises(CredentialError):
        get_secret(bad_name)
    with pytest.raises(CredentialError):
        set_secret(bad_name, "v")
    with pytest.raises(CredentialError):
        delete_secret(bad_name)
    assert credentials.SERVICE_NAME == SERVICE_NAME
