"""CLI cert 子命令单元测试。"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from paper_ethical_reviewer import cli
from paper_ethical_reviewer.certificate import (
    decrypt_payload,
    dpapi_protect,
)

runner = CliRunner()
ON_WINDOWS = pytest.mark.skipif(
    sys.platform != "win32",
    reason="仅 Windows 支持 DPAPI",
)
SECRETS = (
    "sk-dummy-cert",
    "dummy-mineru-token",
    "dummy-paddleocr-key",
)


def _desktop_settings() -> dict[str, Any]:
    """构造桌面设置字典（与证书 fixture 对应）。"""
    return {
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


def _expected_payload() -> dict[str, Any]:
    """构造期望解出的证书载荷。"""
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


def test_cert_help_lists_commands() -> None:
    """Cert --help 列出 export 与 inspect。"""
    result = runner.invoke(cli.app, ["cert", "--help"])
    assert result.exit_code == 0
    assert "export" in result.stdout
    assert "inspect" in result.stdout


@ON_WINDOWS
def test_cert_export_then_inspect_round_trip(tmp_path: Path) -> None:
    """Dummy 设置经 export 导出，inspect 脱敏展示且不泄漏真值。"""
    settings_path = tmp_path / "settings.dat"
    settings_path.write_bytes(
        dpapi_protect(json.dumps(_desktop_settings()).encode("utf-8"))
    )
    cert_path = tmp_path / "out" / "demo.cert"
    result = runner.invoke(
        cli.app,
        [
            "cert",
            "export",
            "--out",
            str(cert_path),
            "--settings",
            str(settings_path),
        ],
    )
    assert result.exit_code == 0, result.output
    assert "证书已导出" in result.stdout
    assert str(cert_path) in result.stdout
    for secret in SECRETS:
        assert secret not in result.stdout
    assert cert_path.is_file()
    assert decrypt_payload(cert_path.read_bytes()) == _expected_payload()
    leftovers = list(cert_path.parent.glob("*.tmp-*"))
    assert leftovers == []

    inspected = runner.invoke(
        cli.app,
        ["cert", "inspect", "--file", str(cert_path)],
    )
    assert inspected.exit_code == 0, inspected.output
    assert "***" in inspected.stdout
    assert "demo-model" in inspected.stdout
    assert "https://example.invalid" in inspected.stdout
    for secret in SECRETS:
        assert secret not in inspected.stdout


@ON_WINDOWS
def test_cert_export_missing_settings_exits_2(tmp_path: Path) -> None:
    """设置文件缺失时退出码 2 且不写出证书。"""
    cert_path = tmp_path / "demo.cert"
    result = runner.invoke(
        cli.app,
        [
            "cert",
            "export",
            "--out",
            str(cert_path),
            "--settings",
            str(tmp_path / "missing.dat"),
        ],
    )
    assert result.exit_code == 2
    assert not cert_path.exists()


@ON_WINDOWS
def test_cert_export_corrupt_settings_exits_2(tmp_path: Path) -> None:
    """设置文件解密失败时退出码 2。"""
    settings_path = tmp_path / "settings.dat"
    settings_path.write_bytes(b"corrupt")
    cert_path = tmp_path / "demo.cert"
    result = runner.invoke(
        cli.app,
        [
            "cert",
            "export",
            "--out",
            str(cert_path),
            "--settings",
            str(settings_path),
        ],
    )
    assert result.exit_code == 2
    assert not cert_path.exists()


def test_cert_inspect_invalid_file_exits_2(tmp_path: Path) -> None:
    """非法证书文件退出码 2。"""
    bad = tmp_path / "bad.cert"
    bad.write_bytes(b"not-a-certificate")
    result = runner.invoke(
        cli.app,
        ["cert", "inspect", "--file", str(bad)],
    )
    assert result.exit_code == 2


def test_cert_inspect_missing_file_exits_2(tmp_path: Path) -> None:
    """证书文件不存在退出码 2。"""
    result = runner.invoke(
        cli.app,
        ["cert", "inspect", "--file", str(tmp_path / "none.cert")],
    )
    assert result.exit_code == 2
