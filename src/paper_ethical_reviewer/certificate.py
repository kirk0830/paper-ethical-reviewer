"""可移植证书的加解密、桌面设置读取与载荷组装。

证书格式（与桌面壳 Rust 侧互通）：
``MAGIC(8B) || nonce(12B) || ciphertext||tag``，AES-256-GCM，
密钥为 ``SHA-256(b"paper-ethical-reviewer-cert-v1")``，AAD 为 ``MAGIC``。
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Literal

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import BaseModel, ConfigDict, Field, ValidationError

MAGIC = b"PERCERT\x01"
_NONCE_SIZE = 12
_TAG_SIZE = 16
_KEY_DOMAIN = b"paper-ethical-reviewer-cert-v1"
_APP_DIR_NAME = "paper-ethical-reviewer"
_SETTINGS_FILE_NAME = "settings.dat"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1
_OCR_MODES = frozenset({"auto", "always", "local"})
_CLOUD_PROVIDERS = frozenset({"mineru", "paddleocr"})
_FALLBACK_PROVIDERS = frozenset({"", "mineru", "paddleocr"})
_SECRET_FIELD_NAMES = frozenset({"api_key", "token"})


class CertificateError(ValueError):
    """证书编解码、校验或桌面设置读取失败。"""


def key() -> bytes:
    """派生证书加解密共享密钥。

    Returns:
        32 字节密钥（SHA-256 摘要）。
    """
    return hashlib.sha256(_KEY_DOMAIN).digest()


class ModelEntry(BaseModel):
    """证书中的单条模型配置。"""

    model_config = ConfigDict(extra="ignore")

    name: str
    efforts: list[str] = Field(default_factory=list)
    context_windows: list[str] = Field(default_factory=list)


class LlmPayload(BaseModel):
    """证书中的 LLM 配置。"""

    model_config = ConfigDict(extra="ignore")

    base_url: str = ""
    api_key: str = ""
    models: list[ModelEntry] = Field(default_factory=list)
    selected_model: str = ""
    selected_effort: str = ""
    selected_context_window: str = ""


class MineruPayload(BaseModel):
    """证书中的 MinerU 配置。"""

    model_config = ConfigDict(extra="ignore")

    token: str = ""


class PaddleOcrPayload(BaseModel):
    """证书中的 PaddleOCR 配置。"""

    model_config = ConfigDict(extra="ignore")

    api_key: str = ""
    url: str = ""
    model: str = ""


class OcrPayload(BaseModel):
    """证书中的 OCR 配置。"""

    model_config = ConfigDict(extra="ignore")

    mode: Literal["auto", "always", "local"] = "auto"
    cloud_provider: Literal["mineru", "paddleocr"] = "mineru"
    fallback_provider: Literal["", "mineru", "paddleocr"] = "paddleocr"
    mineru: MineruPayload = Field(default_factory=MineruPayload)
    paddleocr: PaddleOcrPayload = Field(default_factory=PaddleOcrPayload)


class CertificatePayload(BaseModel):
    """证书顶层明文载荷中除 ``schema`` 外的字段。"""

    model_config = ConfigDict(extra="ignore")

    llm: LlmPayload = Field(default_factory=LlmPayload)
    ocr: OcrPayload = Field(default_factory=OcrPayload)


def encrypt_payload(
    payload: dict[str, Any],
    *,
    nonce: bytes | None = None,
) -> bytes:
    """将载荷序列化为 UTF-8 JSON 并加密为证书字节。

    Args:
        payload: 待加密的证书载荷字典。
        nonce: 可选 12 字节随机数；None 时使用 ``os.urandom(12)``。

    Returns:
        ``MAGIC + nonce + ciphertext||tag`` 字节串。

    Raises:
        CertificateError: nonce 长度不是 12 字节。
    """
    nonce_bytes = os.urandom(_NONCE_SIZE) if nonce is None else nonce
    if len(nonce_bytes) != _NONCE_SIZE:
        raise CertificateError("证书 nonce 必须为 12 字节")
    plaintext = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    ciphertext = AESGCM(key()).encrypt(nonce_bytes, plaintext, MAGIC)
    return MAGIC + nonce_bytes + ciphertext


def decrypt_payload(data: bytes) -> dict[str, Any]:
    """校验并解密证书字节，返回校验后的载荷字典。

    Args:
        data: 证书文件完整字节。

    Returns:
        校验通过的证书载荷字典。

    Raises:
        CertificateError: magic 不符、长度不足、解密失败或 JSON/schema
            不合法。
    """
    if len(data) < len(MAGIC) or not data.startswith(MAGIC):
        raise CertificateError("证书格式错误：缺少有效的 magic 头")
    min_size = len(MAGIC) + _NONCE_SIZE + _TAG_SIZE
    if len(data) < min_size:
        raise CertificateError("证书文件被截断：长度不足")
    nonce = data[len(MAGIC) : len(MAGIC) + _NONCE_SIZE]
    ciphertext = data[len(MAGIC) + _NONCE_SIZE :]
    try:
        plaintext = AESGCM(key()).decrypt(nonce, ciphertext, MAGIC)
    except (InvalidTag, ValueError) as exc:
        raise CertificateError(
            "证书解密失败：数据被篡改或不是有效证书"
        ) from exc
    try:
        raw = json.loads(plaintext.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise CertificateError("证书内容不是有效的 UTF-8 JSON") from exc
    if not isinstance(raw, dict):
        raise CertificateError("证书载荷必须为 JSON 对象")
    schema_value = raw.get("schema")
    if type(schema_value) is not int or schema_value != 1:
        raise CertificateError("不支持的证书 schema 版本")
    try:
        validated = CertificatePayload.model_validate(raw)
    except ValidationError as exc:
        raise CertificateError(f"证书载荷校验失败：{exc}") from exc
    return {"schema": 1, **validated.model_dump()}


def _mask(value: Any) -> Any:
    """递归复制结构并把敏感字段值替换为脱敏标记。

    Args:
        value: 任意 JSON 结构。

    Returns:
        脱敏后的新结构。
    """
    if isinstance(value, dict):
        masked: dict[str, Any] = {}
        for field, item in value.items():
            if field in _SECRET_FIELD_NAMES and isinstance(item, str):
                masked[field] = "***" if item else ""
            else:
                masked[field] = _mask(item)
        return masked
    if isinstance(value, list):
        return [_mask(item) for item in value]
    return value


def masked_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """返回去除敏感真值的载荷副本。

    Args:
        payload: 证书载荷字典。

    Returns:
        所有 ``api_key`` / ``token`` 字段替换为 ``***``（为空时保留空串）
        的副本。
    """
    return _mask(payload)


class _DataBlob(ctypes.Structure):
    """Windows DPAPI 使用的 DATA_BLOB 结构。"""

    _fields_ = [
        ("cbData", ctypes.c_uint32),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _require_windows() -> None:
    """非 Windows 平台抛出 CertificateError。"""
    if sys.platform != "win32":
        raise CertificateError("桌面设置读取仅支持 Windows DPAPI")


def _blob_from_bytes(data: bytes) -> _DataBlob:
    """构造指向字节缓冲区的 DATA_BLOB。

    Args:
        data: 输入字节。

    Returns:
        包含输入缓冲区的 DATA_BLOB；缓冲区随返回值存活。
    """
    buffer = ctypes.create_string_buffer(data, max(len(data), 1))
    return _DataBlob(
        cbData=len(data),
        pbData=ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)),
    )


def _setup_crypt32() -> tuple[Any, Any]:
    """设置 crypt32/kernel32 函数签名。

    Returns:
        ``(crypt32, kernel32)`` 动态链接库对象。
    """
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    blob_ptr = ctypes.POINTER(_DataBlob)
    crypt32.CryptProtectData.argtypes = [
        blob_ptr,
        ctypes.c_wchar_p,
        blob_ptr,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        blob_ptr,
    ]
    crypt32.CryptProtectData.restype = ctypes.c_int
    crypt32.CryptUnprotectData.argtypes = [
        blob_ptr,
        ctypes.POINTER(ctypes.c_wchar_p),
        blob_ptr,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        blob_ptr,
    ]
    crypt32.CryptUnprotectData.restype = ctypes.c_int
    return crypt32, kernel32


def dpapi_protect(data: bytes) -> bytes:
    """用 Windows DPAPI 加密字节（当前用户范围）。

    Args:
        data: 待加密明文。

    Returns:
        DPAPI 密文字节。

    Raises:
        CertificateError: 非 Windows 平台或加密失败。
    """
    _require_windows()
    crypt32, _ = _setup_crypt32()
    blob_in = _blob_from_bytes(data)
    blob_out = _DataBlob()
    ok = crypt32.CryptProtectData(
        ctypes.byref(blob_in),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(blob_out),
    )
    if not ok or not blob_out.pbData or blob_out.cbData == 0:
        code = ctypes.GetLastError()
        raise CertificateError(f"DPAPI 加密失败（错误码 {code}）")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def dpapi_unprotect(data: bytes) -> bytes:
    """用 Windows DPAPI 解密字节。

    Args:
        data: DPAPI 密文字节。

    Returns:
        解密后的明文字节。

    Raises:
        CertificateError: 非 Windows 平台或解密失败。
    """
    _require_windows()
    crypt32, _ = _setup_crypt32()
    blob_in = _blob_from_bytes(data)
    blob_out = _DataBlob()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(blob_in),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(blob_out),
    )
    if not ok:
        code = ctypes.GetLastError()
        raise CertificateError(f"DPAPI 解密失败（错误码 {code}）")
    if not blob_out.pbData or blob_out.cbData == 0:
        raise CertificateError("DPAPI 解密返回空结果")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def default_settings_path() -> Path:
    r"""返回桌面壳设置文件默认路径。

    Returns:
        ``%APPDATA%\paper-ethical-reviewer\settings.dat``。

    Raises:
        CertificateError: 无法读取 APPDATA 环境变量。
    """
    appdata = os.environ.get("APPDATA", "").strip()
    if not appdata:
        raise CertificateError("无法读取环境变量 APPDATA")
    return Path(appdata) / _APP_DIR_NAME / _SETTINGS_FILE_NAME


def read_desktop_settings(path: Path | None = None) -> dict[str, Any]:
    """读取并解密桌面壳 ``settings.dat``（只读，不写回）。

    Args:
        path: 设置文件路径；None 时使用 :func:`default_settings_path`。

    Returns:
        桌面设置 JSON 字典。

    Raises:
        CertificateError: 非 Windows 平台、文件缺失、DPAPI 解密失败或
            内容不是 JSON 对象。
    """
    _require_windows()
    target = default_settings_path() if path is None else path
    try:
        raw = target.read_bytes()
    except OSError as exc:
        raise CertificateError(f"读取桌面设置失败：{target}（{exc}）") from exc
    plain = dpapi_unprotect(raw)
    try:
        parsed = json.loads(plain.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise CertificateError("桌面设置内容不是有效的 UTF-8 JSON") from exc
    if not isinstance(parsed, dict):
        raise CertificateError("桌面设置内容必须为 JSON 对象")
    return parsed


def _text(value: Any) -> str:
    """把任意值安全转为去首尾空白的字符串。

    Args:
        value: 任意值；非字符串返回空串。

    Returns:
        去空白后的字符串。
    """
    return value.strip() if isinstance(value, str) else ""


def _normalize_models(raw: Any) -> list[dict[str, Any]]:
    """规整桌面设置中的模型条目列表。

    Args:
        raw: 原始模型列表。

    Returns:
        每项含 ``name`` / ``efforts`` / ``context_windows`` 的列表。
    """
    models: list[dict[str, Any]] = []
    if not isinstance(raw, list):
        return models
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = _text(item.get("name"))
        if not name:
            continue
        efforts = item.get("efforts")
        windows = item.get("context_windows")
        models.append(
            {
                "name": name,
                "efforts": [
                    _text(value)
                    for value in (efforts if isinstance(efforts, list) else [])
                    if _text(value)
                ],
                "context_windows": [
                    _text(value)
                    for value in (windows if isinstance(windows, list) else [])
                    if _text(value)
                ],
            }
        )
    return models


def _choice(value: Any, allowed: frozenset[str], default: str) -> str:
    """把取值限制在允许集合内，非法时回退默认值。

    Args:
        value: 原始值。
        allowed: 允许的取值集合。
        default: 非法或缺失时的默认值。

    Returns:
        规范化后的取值。
    """
    text = _text(value)
    return text if text in allowed else default


def build_payload(settings: dict[str, Any]) -> dict[str, Any]:
    """从桌面设置组装证书载荷（缺失字段使用默认值）。

    Args:
        settings: 桌面壳设置字典。

    Returns:
        符合 schema 1 的完整证书载荷字典。
    """
    ocr_raw = settings.get("ocr")
    ocr = ocr_raw if isinstance(ocr_raw, dict) else {}
    mineru_raw = ocr.get("mineru")
    mineru = mineru_raw if isinstance(mineru_raw, dict) else {}
    paddle_raw = ocr.get("paddleocr")
    paddle = paddle_raw if isinstance(paddle_raw, dict) else {}
    fallback_value = ocr.get("fallback_provider", "paddleocr")
    return {
        "schema": 1,
        "llm": {
            "base_url": _text(settings.get("base_url")),
            "api_key": _text(settings.get("api_key")),
            "models": _normalize_models(settings.get("models")),
            "selected_model": _text(settings.get("selected_model")),
            "selected_effort": _text(settings.get("selected_effort")),
            "selected_context_window": _text(
                settings.get("selected_context_window")
            ),
        },
        "ocr": {
            "mode": _choice(ocr.get("mode"), _OCR_MODES, "auto"),
            "cloud_provider": _choice(
                ocr.get("cloud_provider"), _CLOUD_PROVIDERS, "mineru"
            ),
            "fallback_provider": _choice(
                fallback_value, _FALLBACK_PROVIDERS, "paddleocr"
            ),
            "mineru": {"token": _text(mineru.get("token"))},
            "paddleocr": {
                "api_key": _text(paddle.get("api_key")),
                "url": _text(paddle.get("url")),
                "model": _text(paddle.get("model")),
            },
        },
    }
