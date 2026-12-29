"""证书模块单元测试。"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from paper_ethical_reviewer.certificate import (
    MAGIC,
    CertificateError,
    build_payload,
    decrypt_payload,
    dpapi_protect,
    dpapi_unprotect,
    encrypt_payload,
    key,
    masked_payload,
    read_desktop_settings,
)

FIXTURE_PATH = (
    Path(__file__).resolve().parents[1] / "fixtures" / "cert-sample.cert"
)
KNOWN_VECTOR_HEX = (
    "5045524345525401"
    "000000000000000000000000"
    "ae5b40d647e3184ee0b6f87f7a75f091d8069e2f6d009511b6e044dd"
)
ON_WINDOWS = pytest.mark.skipif(
    sys.platform != "win32",
    reason="仅 Windows 支持 DPAPI",
)


def _dummy_payload() -> dict[str, Any]:
    """构造与 fixture 一致的 dummy 证书载荷。"""
    return {
        "schema": 1,
        "llm": {
            "base_url": "https://example.invalid",
            "api_key": "sk-dummy-cert",
            "models": [
                {
                    "name": "demo-model",
                    "efforts": ["low", "high"],
                    "context_windows": ["400K"],
                }
            ],
            "selected_model": "demo-model",
            "selected_effort": "low",
            "selected_context_window": "400K",
        },
        "ocr": {
            "mode": "auto",
            "cloud_provider": "mineru",
            "fallback_provider": "paddleocr",
            "mineru": {"token": "dummy-mineru-token"},
            "paddleocr": {
                "api_key": "dummy-paddleocr-key",
                "url": "https://example.invalid/paddle",
                "model": "demo-ocr-model",
            },
        },
    }


def _raw_cert(plaintext: bytes) -> bytes:
    """用固定零 nonce 直接构造加密证书字节。"""
    nonce = b"\x00" * 12
    ciphertext = AESGCM(key()).encrypt(nonce, plaintext, MAGIC)
    return MAGIC + nonce + ciphertext


def test_key_is_sha256_digest() -> None:
    """密钥为约定域串的 SHA-256 摘要（32 字节）。"""
    expected = hashlib.sha256(b"paper-ethical-reviewer-cert-v1").digest()
    assert key() == expected
    assert len(key()) == 32


def test_known_answer_vector() -> None:
    """固定 nonce 与明文时加密结果与已知 hex 完全一致。"""
    data = encrypt_payload({"schema": 1}, nonce=b"\x00" * 12)
    assert data.hex() == KNOWN_VECTOR_HEX
    assert data.startswith(MAGIC)
    decrypted = decrypt_payload(data)
    assert decrypted["schema"] == 1
    assert decrypted["llm"]["base_url"] == ""


def test_encrypt_decrypt_round_trip() -> None:
    """完整 payload 加密后可无损解密。"""
    payload = _dummy_payload()
    data = encrypt_payload(payload)
    assert data.startswith(MAGIC)
    assert len(data) > len(MAGIC) + 12 + 16
    assert decrypt_payload(data) == payload


def test_encrypt_nonce_must_be_twelve_bytes() -> None:
    """非 12 字节 nonce 抛 CertificateError。"""
    with pytest.raises(CertificateError):
        encrypt_payload({"schema": 1}, nonce=b"\x00" * 11)


def test_encrypt_uses_fresh_nonce() -> None:
    """两次加密同一载荷产生不同密文。"""
    payload = {"schema": 1}
    first = encrypt_payload(payload)
    second = encrypt_payload(payload)
    assert first != second
    assert decrypt_payload(first)["schema"] == 1
    assert decrypt_payload(second)["schema"] == 1


def test_decrypt_wrong_magic_raises() -> None:
    """Magic 不符时抛 CertificateError。"""
    data = bytearray(encrypt_payload({"schema": 1}))
    data[0] = ord("X")
    with pytest.raises(CertificateError, match="magic"):
        decrypt_payload(bytes(data))


def test_decrypt_short_magic_raises() -> None:
    """内容短于 magic 时抛 CertificateError。"""
    with pytest.raises(CertificateError):
        decrypt_payload(b"PER")


@pytest.mark.parametrize("cut", [0, 8, 19, 20, 30])
def test_decrypt_truncated_raises(cut: int) -> None:
    """截断的证书抛 CertificateError。"""
    data = encrypt_payload({"schema": 1})
    with pytest.raises(CertificateError):
        decrypt_payload(data[:cut])


def test_decrypt_tampered_tag_raises() -> None:
    """篡改 GCM tag 抛 CertificateError。"""
    data = bytearray(encrypt_payload(_dummy_payload()))
    data[-1] ^= 0x01
    with pytest.raises(CertificateError):
        decrypt_payload(bytes(data))


def test_decrypt_tampered_ciphertext_raises() -> None:
    """篡改密文任意字节抛 CertificateError。"""
    data = bytearray(encrypt_payload(_dummy_payload()))
    data[25] ^= 0xFF
    with pytest.raises(CertificateError):
        decrypt_payload(bytes(data))


def test_decrypt_error_message_has_no_key_material() -> None:
    """错误消息不泄漏密钥字节。"""
    data = bytearray(encrypt_payload({"schema": 1}))
    data[-1] ^= 0x01
    with pytest.raises(CertificateError) as excinfo:
        decrypt_payload(bytes(data))
    assert key().hex() not in str(excinfo.value)


def test_decrypt_non_json_raises() -> None:
    """明文不是 JSON 时抛 CertificateError。"""
    with pytest.raises(CertificateError, match="JSON"):
        decrypt_payload(_raw_cert(b"not-json"))


def test_decrypt_non_object_payload_raises() -> None:
    """明文 JSON 不是对象时抛 CertificateError。"""
    with pytest.raises(CertificateError, match="对象"):
        decrypt_payload(_raw_cert(b"[1, 2, 3]"))


@pytest.mark.parametrize("schema", [2, 0, "1", None])
def test_decrypt_unsupported_schema_raises(schema: Any) -> None:
    """Schema 不为整数 1 时抛 CertificateError。"""
    plaintext = json.dumps({"schema": schema}).encode("utf-8")
    with pytest.raises(CertificateError, match="schema"):
        decrypt_payload(_raw_cert(plaintext))


def test_decrypt_invalid_field_raises() -> None:
    """OCR mode 非法时校验失败抛 CertificateError。"""
    payload = _dummy_payload()
    payload["ocr"]["mode"] = "bogus"
    plaintext = json.dumps(payload).encode("utf-8")
    with pytest.raises(CertificateError, match="校验"):
        decrypt_payload(_raw_cert(plaintext))


def test_masked_payload_hides_all_secrets() -> None:
    """脱敏后不包含任何密钥真值。"""
    payload = _dummy_payload()
    masked = masked_payload(payload)
    text = json.dumps(masked, ensure_ascii=False)
    for secret in (
        "sk-dummy-cert",
        "dummy-mineru-token",
        "dummy-paddleocr-key",
    ):
        assert secret not in text
    assert masked["llm"]["api_key"] == "***"
    assert masked["ocr"]["mineru"]["token"] == "***"
    assert masked["ocr"]["paddleocr"]["api_key"] == "***"
    assert masked["llm"]["base_url"] == "https://example.invalid"
    assert payload["llm"]["api_key"] == "sk-dummy-cert"


def test_masked_payload_empty_secret_stays_empty() -> None:
    """未配置的密钥保持空串而非 ***。"""
    payload = _dummy_payload()
    payload["llm"]["api_key"] = ""
    payload["ocr"]["mineru"]["token"] = ""
    masked = masked_payload(payload)
    assert masked["llm"]["api_key"] == ""
    assert masked["ocr"]["mineru"]["token"] == ""


def test_fixture_decrypts_to_dummy_payload() -> None:
    """入库 fixture 可解密为约定的 dummy 载荷。"""
    data = FIXTURE_PATH.read_bytes()
    assert data.startswith(MAGIC)
    assert decrypt_payload(data) == _dummy_payload()


def test_build_payload_from_full_desktop_settings() -> None:
    """完整桌面设置（含 ocr）组装为等价载荷。"""
    settings = {
        "base_url": "https://example.invalid",
        "api_key": "sk-dummy-cert",
        "models": [
            {
                "name": "demo-model",
                "efforts": ["low", "high"],
                "context_windows": ["400K"],
            }
        ],
        "selected_model": "demo-model",
        "selected_effort": "low",
        "selected_context_window": "400K",
        "ocr": {
            "mode": "auto",
            "cloud_provider": "mineru",
            "fallback_provider": "paddleocr",
            "mineru": {"token": "dummy-mineru-token"},
            "paddleocr": {
                "api_key": "dummy-paddleocr-key",
                "url": "https://example.invalid/paddle",
                "model": "demo-ocr-model",
            },
        },
    }
    assert build_payload(settings) == _dummy_payload()


def test_build_payload_missing_ocr_uses_defaults() -> None:
    """缺少 ocr 字段时使用默认 auto/mineru/paddleocr/空凭据。"""
    payload = build_payload(
        {
            "base_url": " https://example.invalid ",
            "api_key": "sk-dummy-cert",
            "models": [{"name": "demo-model"}],
        }
    )
    assert payload["schema"] == 1
    assert payload["llm"]["base_url"] == "https://example.invalid"
    assert payload["llm"]["models"] == [
        {"name": "demo-model", "efforts": [], "context_windows": []}
    ]
    assert payload["ocr"] == {
        "mode": "auto",
        "cloud_provider": "mineru",
        "fallback_provider": "paddleocr",
        "mineru": {"token": ""},
        "paddleocr": {"api_key": "", "url": "", "model": ""},
    }


def test_build_payload_invalid_ocr_values_fallback() -> None:
    """非法 OCR 取值回退默认，空 fallback 保留禁用降级。"""
    payload = build_payload(
        {
            "ocr": {
                "mode": "weird",
                "cloud_provider": "nope",
                "fallback_provider": "",
            }
        }
    )
    assert payload["ocr"]["mode"] == "auto"
    assert payload["ocr"]["cloud_provider"] == "mineru"
    assert payload["ocr"]["fallback_provider"] == ""
    invalid_fallback = build_payload({"ocr": {"fallback_provider": "bogus"}})
    assert invalid_fallback["ocr"]["fallback_provider"] == "paddleocr"


@ON_WINDOWS
def test_dpapi_round_trip() -> None:
    """DPAPI 加解密往返一致。"""
    data = b'{"hello":"dpapi"}'
    encrypted = dpapi_protect(data)
    assert encrypted != data
    assert dpapi_unprotect(encrypted) == data


@ON_WINDOWS
def test_read_desktop_settings_round_trip(tmp_path: Path) -> None:
    """DPAPI 保护的设置文件可被读取还原。"""
    settings = _dummy_payload()
    blob = dpapi_protect(
        json.dumps(settings, ensure_ascii=False).encode("utf-8")
    )
    path = tmp_path / "settings.dat"
    path.write_bytes(blob)
    assert read_desktop_settings(path) == settings


@ON_WINDOWS
def test_read_desktop_settings_missing_file(tmp_path: Path) -> None:
    """设置文件缺失抛 CertificateError。"""
    missing = tmp_path / "nope.dat"
    with pytest.raises(CertificateError, match="读取桌面设置失败"):
        read_desktop_settings(missing)


@ON_WINDOWS
def test_read_desktop_settings_corrupt_blob(tmp_path: Path) -> None:
    """非 DPAPI 密文抛 CertificateError。"""
    path = tmp_path / "settings.dat"
    path.write_bytes(b"not-a-dpapi-blob")
    with pytest.raises(CertificateError, match="DPAPI"):
        read_desktop_settings(path)


@ON_WINDOWS
def test_read_desktop_settings_invalid_json(tmp_path: Path) -> None:
    """DPAPI 解密后非 JSON 对象抛 CertificateError。"""
    path = tmp_path / "settings.dat"
    path.write_bytes(dpapi_protect(b"[]"))
    with pytest.raises(CertificateError, match="对象"):
        read_desktop_settings(path)
