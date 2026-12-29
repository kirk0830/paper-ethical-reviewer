"""pipeline 构建 OCR 客户端时的会话环境变量覆盖测试。"""

from __future__ import annotations

import pytest

from paper_ethical_reviewer import pipeline
from paper_ethical_reviewer.config import AppConfig
from paper_ethical_reviewer.env_overrides import (
    ENV_OCR_MINERU_TOKEN,
    ENV_OCR_PADDLEOCR_API_KEY,
    ENV_OCR_PADDLEOCR_MODEL,
    ENV_OCR_PADDLEOCR_URL,
)


def test_build_cloud_extractors_prefers_session_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PAPER_REVIEW_OCR_* 凭据/地址/模型优先于凭据管理器。"""

    def fail_get_secret(name: str) -> str | None:
        raise AssertionError(f"覆盖值存在时不应读取凭据管理器: {name}")

    monkeypatch.setattr(pipeline, "get_secret", fail_get_secret)
    monkeypatch.setenv(ENV_OCR_MINERU_TOKEN, " env-mineru-token ")
    monkeypatch.setenv(ENV_OCR_PADDLEOCR_API_KEY, " env-paddle-key ")
    monkeypatch.setenv(ENV_OCR_PADDLEOCR_URL, " https://example.invalid/jobs ")
    monkeypatch.setenv(ENV_OCR_PADDLEOCR_MODEL, " env-ocr-model ")
    extractors = pipeline.build_cloud_extractors(AppConfig())
    assert set(extractors) == {"mineru", "paddleocr"}
    mineru = extractors["mineru"]
    assert mineru._headers()["Authorization"] == "Bearer env-mineru-token"
    paddle = extractors["paddleocr"]
    assert paddle._headers()["Authorization"] == "Bearer env-paddle-key"
    assert paddle._jobs_url() == "https://example.invalid/jobs"
    assert paddle._model == "env-ocr-model"


def test_build_cloud_extractors_falls_back_to_secret_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """未设置覆盖环境变量时回退凭据管理器，空值不创建抽取器。"""
    secrets = {
        "ocr.mineru.token": "store-mineru-token",
        "ocr.paddleocr.api_key": "store-paddle-key",
    }
    monkeypatch.setattr(
        pipeline,
        "get_secret",
        lambda name: secrets.get(name),
    )
    for name in (
        ENV_OCR_MINERU_TOKEN,
        ENV_OCR_PADDLEOCR_API_KEY,
        ENV_OCR_PADDLEOCR_URL,
        ENV_OCR_PADDLEOCR_MODEL,
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("PADDLE_OCR_URL", raising=False)
    monkeypatch.delenv("PADDLE_OCR_MODEL", raising=False)
    extractors = pipeline.build_cloud_extractors(AppConfig())
    assert set(extractors) == {"mineru", "paddleocr"}
    assert (
        extractors["mineru"]._headers()["Authorization"]
        == "Bearer store-mineru-token"
    )
    assert (
        extractors["paddleocr"]._headers()["Authorization"]
        == "Bearer store-paddle-key"
    )

    monkeypatch.setattr(pipeline, "get_secret", lambda name: None)
    assert pipeline.build_cloud_extractors(AppConfig()) == {}
