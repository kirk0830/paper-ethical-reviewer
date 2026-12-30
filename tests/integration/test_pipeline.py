"""审查 pipeline 集成测试：自造 PDF + MockTransport 假 LLM。"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import keyring
import pytest

from paper_ethical_reviewer import pipeline
from paper_ethical_reviewer.config import AppConfig, ConfigError
from paper_ethical_reviewer.discover import discover_papers
from paper_ethical_reviewer.events import EventEmitter
from paper_ethical_reviewer.extract.base import (
    ExtractionResult,
    Extractor,
)
from paper_ethical_reviewer.extract.local import LocalTextExtractor
from paper_ethical_reviewer.extract.mineru_api import MinerUApiExtractor
from paper_ethical_reviewer.extract.paddleocr_api import PaddleOcrApiExtractor
from paper_ethical_reviewer.llm import LlmClient, prompt_sha256
from paper_ethical_reviewer.pipeline import (
    RunCancelled,
    build_cloud_extractors,
    build_llm_client,
    cloud_order,
    run_review,
)

pytestmark = pytest.mark.integration

_PROMPT = "审查标准文本"
_REVIEW_CONTENT = json.dumps(
    {
        "verdict": {"risk_level": "low", "summary": "总体风险较低"},
        "issues": [
            {
                "category": "data",
                "severity": "major",
                "evidence_grade": "B",
                "title": "数据描述不完整",
                "description": "问题描述",
                "evidence": [
                    {
                        "document": "paper.pdf",
                        "location": "p.1",
                        "quote": "First line",
                    }
                ],
                "rationale": "理由",
                "suggestion": "建议",
            }
        ],
        "limitations": ["无法运行代码复算"],
    },
    ensure_ascii=False,
)


def _load_pdf_factory() -> ModuleType:
    """从 fixtures 目录加载自造 PDF 工厂模块。

    Returns:
        已执行的 pdf_factory 模块。
    """
    path = Path(__file__).resolve().parents[1] / "fixtures" / "pdf_factory.py"
    spec = importlib.util.spec_from_file_location("pdf_factory", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载 pdf_factory")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_factory = _load_pdf_factory()


def _cfg(
    *,
    ocr_mode: str = "auto",
    cloud_provider: str = "mineru",
    fallback: str = "paddleocr",
    vision_enabled: bool = False,
    vision_dpi: int = 150,
    max_images: int = 8,
) -> AppConfig:
    """构造测试用配置。

    Args:
        ocr_mode: OCR 模式。
        cloud_provider: 云端主后端。
        fallback: 云端降级后端。
        vision_enabled: 多模态视觉开关。
        vision_dpi: 页面渲染 DPI。
        max_images: 单请求图像数上限。

    Returns:
        应用配置实例。
    """
    return AppConfig(
        llm={
            "base_url": "https://api.example.com/v1",
            "model": "test-model",
            "reasoning_effort": "high",
        },
        ocr={
            "mode": ocr_mode,
            "cloud_provider": cloud_provider,
            "fallback_provider": fallback,
        },
        vision={
            "enabled": vision_enabled,
            "dpi": vision_dpi,
            "max_images_per_request": max_images,
        },
    )


def _chat_response(
    content: str = _REVIEW_CONTENT,
    *,
    prompt_tokens: int = 11,
    completion_tokens: int = 7,
) -> httpx.Response:
    """构造成功的 chat completions 响应。

    Args:
        content: choices[0].message.content。
        prompt_tokens: 输入 token 数。
        completion_tokens: 输出 token 数。

    Returns:
        HTTP 200 响应。
    """
    return httpx.Response(
        200,
        json={
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": content,
                    }
                }
            ],
            "model": "test-model",
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
            },
        },
    )


def _make_client(
    handler: Callable[[httpx.Request], httpx.Response] | None = None,
) -> tuple[LlmClient, list[httpx.Request]]:
    """构造带 MockTransport 的 LlmClient。

    Args:
        handler: MockTransport 处理函数；None 时恒返回合法审查 JSON。

    Returns:
        元组 ``(client, requests)``。
    """
    requests: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if handler is None:
            return _chat_response()
        return handler(request)

    client = LlmClient(
        "https://api.example.com/v1",
        "sk-test-secret",
        "test-model",
        transport=httpx.MockTransport(wrapped),
        sleep=lambda _seconds: None,
        max_retries=0,
    )
    return client, requests


def _new_emitter() -> tuple[EventEmitter, io.StringIO]:
    """构造写入内存流的发射器。

    Returns:
        元组 ``(emitter, stream)``。
    """
    stream = io.StringIO()
    return EventEmitter(stream=stream), stream


def _events(stream: io.StringIO) -> list[dict[str, Any]]:
    """解析 NDJSON 事件流。

    Args:
        stream: 事件写入的内存流。

    Returns:
        事件字典列表。
    """
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def _write_pdf(path: Path, data: bytes) -> str:
    """写入 PDF 并返回 sha256。

    Args:
        path: 目标路径。
        data: PDF 字节。

    Returns:
        sha256 十六进制摘要。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def test_single_paper_success_and_report_fields(tmp_path: Path) -> None:
    """单篇成功：报告三文件存在、字段正确、首次 cache_hit=False。"""
    pdf_path = tmp_path / "paper.pdf"
    sha256 = _write_pdf(pdf_path, _factory.single_column_pdf())
    out_root = tmp_path / "reports"
    cache_root = tmp_path / "cache"
    client, requests = _make_client()
    emitter, stream = _new_emitter()
    summary = run_review(
        [pdf_path],
        cfg=_cfg(),
        prompt=_PROMPT,
        output_dir=out_root,
        cache_root=cache_root,
        llm_client=client,
        cloud_extractors={},
        emit=emitter,
    )
    assert summary.ok_count == 1
    assert summary.failed_count == 0
    outcome = summary.outcomes[0]
    paper_id = discover_papers([pdf_path])[0].paper_id
    assert outcome.status == "ok"
    assert outcome.error is None
    assert outcome.paper_id == paper_id
    report_dir = out_root / paper_id
    assert outcome.report_dir == report_dir
    assert (report_dir / "report.json").is_file()
    assert (report_dir / "report.md").is_file()
    assert (report_dir / "llm_raw.txt").read_text(encoding="utf-8") == (
        _REVIEW_CONTENT
    )
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert data["schema_version"] == "1.1"
    assert data["limitations"] == ["无法运行代码复算"]
    assert data["paper"] == {
        "id": paper_id,
        "documents": [{"file": "paper.pdf", "role": "main", "sha256": sha256}],
    }
    assert data["verdict"] == {
        "risk_level": "low",
        "summary": "总体风险较低",
    }
    assert len(data["issues"]) == 1
    assert data["issues"][0]["title"] == "数据描述不完整"
    assert data["issues"][0]["evidence_grade"] == "B"
    run = data["run"]
    assert run["model"] == "test-model"
    assert run["reasoning_effort"] == "high"
    assert run["prompt_sha256"] == prompt_sha256(_PROMPT)
    assert run["mode"] == "single"
    assert run["usage"] == {"prompt_tokens": 11, "completion_tokens": 7}
    assert isinstance(run["duration_s"], (int, float))
    assert run["extraction"] == [
        {
            "file": "paper.pdf",
            "backend": "pypdfium2",
            "cache_hit": False,
            "pages": 1,
            "quality_ok": True,
        }
    ]
    events = _events(stream)
    extract_finished = [
        event for event in events if event["event"] == "extract_finished"
    ]
    assert len(extract_finished) == 1
    assert extract_finished[0]["cache_hit"] is False
    assert len(requests) == 1
    body = json.loads(requests[0].content.decode("utf-8"))
    assert body["messages"][0]["role"] == "system"
    assert (
        "First line of the single column page."
        in (body["messages"][1]["content"])
    )
    assert "审查标准文本" in body["messages"][1]["content"]


def test_second_run_uses_cache_without_local_extract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """再次运行命中缓存：cache_hit=True 且不再调用本地抽取器。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _factory.single_column_pdf())
    out_root = tmp_path / "reports"
    cache_root = tmp_path / "cache"
    client, _requests = _make_client()
    first_summary = run_review(
        [pdf_path],
        cfg=_cfg(),
        prompt=_PROMPT,
        output_dir=out_root,
        cache_root=cache_root,
        llm_client=client,
        cloud_extractors={},
    )
    assert first_summary.ok_count == 1

    calls: list[Path] = []

    class _NoExtractLocal:
        """缓存命中时不应被调用的本地抽取器替身。"""

        name = LocalTextExtractor.name
        version = LocalTextExtractor.version

        def extract(self, pdf_path: Path) -> ExtractionResult:
            """记录被调用并报错，用于确认缓存命中路径。"""
            calls.append(pdf_path)
            raise AssertionError("缓存命中时不应调用本地抽取器")

    monkeypatch.setattr(pipeline, "LocalTextExtractor", _NoExtractLocal)
    emitter, stream = _new_emitter()
    second_summary = run_review(
        [pdf_path],
        cfg=_cfg(),
        prompt=_PROMPT,
        output_dir=out_root,
        cache_root=cache_root,
        llm_client=client,
        cloud_extractors={},
        emit=emitter,
    )
    assert calls == []
    assert second_summary.ok_count == 1
    events = _events(stream)
    extract_finished = [
        event for event in events if event["event"] == "extract_finished"
    ]
    assert extract_finished[0]["cache_hit"] is True
    report_dir = second_summary.outcomes[0].report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert data["run"]["extraction"][0]["cache_hit"] is True


def test_event_sequence_and_ndjson(tmp_path: Path) -> None:
    """事件顺序符合契约且每行可被 json.loads 解析。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _factory.single_column_pdf())
    out_root = tmp_path / "reports"
    client, _requests = _make_client()
    emitter, stream = _new_emitter()
    summary = run_review(
        [pdf_path],
        cfg=_cfg(),
        prompt=_PROMPT,
        output_dir=out_root,
        cache_root=tmp_path / "cache",
        llm_client=client,
        cloud_extractors={},
        emit=emitter,
    )
    assert summary.ok_count == 1
    lines = stream.getvalue().splitlines()
    events = [json.loads(line) for line in lines]
    names = [event["event"] for event in events]
    assert names == [
        "run_started",
        "paper_started",
        "extract_started",
        "extract_finished",
        "llm_started",
        "llm_plan",
        "llm_finished",
        "report_written",
        "paper_finished",
        "run_finished",
    ]
    paper_id = summary.outcomes[0].paper_id
    report_dir = out_root / paper_id
    by_name = {event["event"]: event for event in events}
    assert by_name["run_started"]["count"] == 1
    assert by_name["run_started"]["papers"] == [paper_id]
    assert by_name["paper_started"]["paper_id"] == paper_id
    assert by_name["paper_started"]["files"] == ["paper.pdf"]
    assert by_name["extract_started"]["file"] == "paper.pdf"
    assert by_name["extract_started"]["role"] == "main"
    assert by_name["extract_finished"]["backend"] == "pypdfium2"
    assert by_name["extract_finished"]["pages"] == 1
    assert by_name["extract_finished"]["quality_ok"] is True
    assert by_name["llm_started"]["model"] == "test-model"
    assert by_name["llm_plan"] == {
        "event": "llm_plan",
        "mode": "single",
        "batches": 0,
    }
    assert by_name["llm_finished"] == {
        "event": "llm_finished",
        "mode": "single",
        "calls": 1,
        "prompt_tokens": 11,
        "completion_tokens": 7,
    }
    assert by_name["report_written"]["paper_id"] == paper_id
    assert by_name["report_written"]["report_dir"] == str(report_dir)
    assert by_name["paper_finished"]["status"] == "ok"
    assert by_name["run_finished"] == {
        "event": "run_finished",
        "ok": 1,
        "failed": 0,
        "cancelled": False,
    }


def test_batch_failure_isolation(tmp_path: Path) -> None:
    """批处理中损坏 PDF 与 LLM 报错仅使该篇失败，其余继续。"""
    root = tmp_path / "papers"
    _write_pdf(root / "a_ok" / "main.pdf", _factory.single_column_pdf())
    _write_pdf(root / "b_broken" / "main.pdf", _factory.broken_pdf())
    _write_pdf(root / "c_llm" / "main.pdf", _factory.two_column_pdf())

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        user_content = body["messages"][1]["content"]
        if "Left column" in user_content:
            return httpx.Response(500, json={"error": "server down"})
        return _chat_response()

    client, requests = _make_client(handler)
    emitter, stream = _new_emitter()
    summary = run_review(
        [root],
        cfg=_cfg(),
        prompt=_PROMPT,
        output_dir=tmp_path / "reports",
        cache_root=tmp_path / "cache",
        llm_client=client,
        cloud_extractors={},
        batch=True,
        emit=emitter,
    )
    assert [item.status for item in summary.outcomes] == [
        "ok",
        "failed",
        "failed",
    ]
    assert summary.ok_count == 1
    assert summary.failed_count == 2
    ok_outcome, broken_outcome, llm_outcome = summary.outcomes
    assert ok_outcome.report_dir is not None
    assert broken_outcome.report_dir is None
    assert broken_outcome.error
    assert llm_outcome.report_dir is None
    assert llm_outcome.error is not None
    assert "HTTP 500" in llm_outcome.error
    assert len(requests) == 2
    events = _events(stream)
    failed_events = [
        event for event in events if event["event"] == "paper_failed"
    ]
    assert {event["paper_id"] for event in failed_events} == {
        broken_outcome.paper_id,
        llm_outcome.paper_id,
    }
    assert all(event["error"] for event in failed_events)
    run_finished = [e for e in events if e["event"] == "run_finished"][-1]
    assert run_finished["ok"] == 1
    assert run_finished["failed"] == 2
    assert run_finished["cancelled"] is False


def test_cancel_event_raises_run_cancelled(tmp_path: Path) -> None:
    """预设取消事件时抛出 RunCancelled 并输出 cancelled 事件。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _factory.single_column_pdf())
    client, requests = _make_client()
    cancel_event = threading.Event()
    cancel_event.set()
    emitter, stream = _new_emitter()
    with pytest.raises(RunCancelled):
        run_review(
            [pdf_path],
            cfg=_cfg(),
            prompt=_PROMPT,
            output_dir=tmp_path / "reports",
            cache_root=tmp_path / "cache",
            llm_client=client,
            cloud_extractors={},
            emit=emitter,
            cancel_event=cancel_event,
        )
    assert requests == []
    events = _events(stream)
    assert [event["event"] for event in events] == [
        "run_started",
        "run_finished",
    ]
    assert events[-1]["cancelled"] is True
    assert events[-1]["ok"] == 0
    assert events[-1]["failed"] == 0
    assert not (tmp_path / "reports").exists()


def test_ocr_mode_override(tmp_path: Path) -> None:
    """ocr_mode 参数覆盖配置中的 ocr.mode（双向验证）。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _factory.single_column_pdf())
    client, _requests = _make_client()
    emitter_local, stream_local = _new_emitter()
    local_summary = run_review(
        [pdf_path],
        cfg=_cfg(ocr_mode="always"),
        prompt=_PROMPT,
        output_dir=tmp_path / "out_local",
        cache_root=tmp_path / "cache_local",
        llm_client=client,
        cloud_extractors={},
        ocr_mode="local",
        emit=emitter_local,
    )
    assert local_summary.ok_count == 1
    local_events = _events(stream_local)
    local_finished = [
        event for event in local_events if event["event"] == "extract_finished"
    ]
    assert local_finished[0]["backend"] == "pypdfium2"

    class _FakeCloud:
        """注入的假云端抽取器。"""

        name = "mineru-api"
        version = "1"

        def extract(self, pdf_path: Path) -> ExtractionResult:
            """返回固定的云端抽取结果。"""
            del pdf_path
            return ExtractionResult(
                markdown="<!-- page: 1 -->\nCloud extracted text",
                pages=1,
                backend="mineru-api",
                backend_version="1",
                quality_ok=True,
            )

    fake_cloud: dict[str, Extractor] = {"mineru": _FakeCloud()}
    emitter_cloud, stream_cloud = _new_emitter()
    cloud_summary = run_review(
        [pdf_path],
        cfg=_cfg(ocr_mode="local"),
        prompt=_PROMPT,
        output_dir=tmp_path / "out_cloud",
        cache_root=tmp_path / "cache_cloud",
        llm_client=client,
        cloud_extractors=fake_cloud,
        ocr_mode="always",
        emit=emitter_cloud,
    )
    assert cloud_summary.ok_count == 1
    cloud_events = _events(stream_cloud)
    cloud_finished = [
        event for event in cloud_events if event["event"] == "extract_finished"
    ]
    assert cloud_finished[0]["backend"] == "mineru-api"
    report_dir = cloud_summary.outcomes[0].report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert data["run"]["extraction"][0]["backend"] == "mineru-api"


def test_no_cache_forces_reextraction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """no_cache=False 命中缓存，no_cache=True 强制重抽。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _factory.single_column_pdf())
    cache_root = tmp_path / "cache"
    out_root = tmp_path / "reports"
    calls: list[Path] = []
    real_local = LocalTextExtractor()

    class _CountingLocal:
        """记录 extract 调用次数的本地抽取器包装。"""

        name = LocalTextExtractor.name
        version = LocalTextExtractor.version

        def extract(self, pdf_path: Path) -> ExtractionResult:
            """记录调用并委托真实本地抽取器。"""
            calls.append(Path(pdf_path))
            return real_local.extract(pdf_path)

    monkeypatch.setattr(pipeline, "LocalTextExtractor", _CountingLocal)
    client, _requests = _make_client()

    def run_once(*, no_cache: bool) -> dict[str, Any]:
        """运行一次并返回 extract_finished 事件。"""
        emitter, stream = _new_emitter()
        summary = run_review(
            [pdf_path],
            cfg=_cfg(),
            prompt=_PROMPT,
            output_dir=out_root,
            cache_root=cache_root,
            llm_client=client,
            cloud_extractors={},
            no_cache=no_cache,
            emit=emitter,
        )
        assert summary.ok_count == 1
        events = _events(stream)
        return next(
            event for event in events if event["event"] == "extract_finished"
        )

    first = run_once(no_cache=False)
    second = run_once(no_cache=False)
    third = run_once(no_cache=True)
    assert len(calls) == 2
    assert first["cache_hit"] is False
    assert second["cache_hit"] is True
    assert third["cache_hit"] is False


def test_build_llm_client_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """build_llm_client 校验配置与密钥，支持调用方覆盖密钥。"""
    monkeypatch.delenv("PARATERA_MAAS_URL", raising=False)
    cfg = _cfg()
    monkeypatch.setattr(pipeline, "get_secret", lambda name: None)
    with pytest.raises(ConfigError):
        build_llm_client(cfg)

    override_cfg = cfg.model_copy(deep=True)
    override_cfg.llm.base_url = ""
    with pytest.raises(ConfigError, match="PARATERA_MAAS_URL"):
        build_llm_client(override_cfg, api_key_override="sk-x")

    model_cfg = cfg.model_copy(deep=True)
    model_cfg.llm.model = ""
    with pytest.raises(ConfigError):
        build_llm_client(model_cfg, api_key_override="sk-x")

    def fail_secret(name: str) -> str | None:
        raise AssertionError("提供覆盖密钥时不应读取凭据")

    monkeypatch.setattr(pipeline, "get_secret", fail_secret)
    client = build_llm_client(cfg, api_key_override="sk-override")
    assert isinstance(client, LlmClient)
    with pytest.raises(ConfigError):
        build_llm_client(cfg, api_key_override="")


def test_build_llm_client_env_fallback_and_priority(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """base_url 为空时回退 PARATERA_MAAS_URL；配置有值时优先配置。"""
    captured: list[tuple[str, str, str]] = []

    def fake_client(
        base_url: str,
        api_key: str,
        model: str,
        **kwargs: Any,
    ) -> object:
        del kwargs
        captured.append((base_url, api_key, model))
        return object()

    monkeypatch.setattr(pipeline, "LlmClient", fake_client)
    monkeypatch.setenv("PARATERA_MAAS_URL", "https://env.example/v1")
    cfg = _cfg()
    cfg.llm.base_url = ""
    build_llm_client(cfg, api_key_override="sk-x")
    assert captured[-1] == (
        "https://env.example/v1",
        "sk-x",
        "test-model",
    )

    cfg2 = _cfg()
    build_llm_client(cfg2, api_key_override="sk-y")
    assert captured[-1][0] == "https://api.example.com/v1"

    monkeypatch.delenv("PARATERA_MAAS_URL", raising=False)
    with pytest.raises(ConfigError, match="PARATERA_MAAS_URL"):
        build_llm_client(cfg, api_key_override="sk-z")


def test_build_llm_client_api_key_priority(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证 API key 优先级：命令行覆盖 > 会话环境变量 > get_secret。"""
    captured: list[str] = []

    def fake_client(
        base_url: str,
        api_key: str,
        model: str,
        **kwargs: Any,
    ) -> object:
        del base_url, model, kwargs
        captured.append(api_key)
        return object()

    monkeypatch.setattr(pipeline, "LlmClient", fake_client)
    cfg = _cfg()
    secret_calls: list[str] = []

    def fake_secret(name: str) -> str | None:
        secret_calls.append(name)
        return "sk-secret"

    monkeypatch.setattr(pipeline, "get_secret", fake_secret)
    monkeypatch.setenv("PAPER_REVIEW_LLM_API_KEY", "sk-env")

    build_llm_client(cfg, api_key_override="sk-cli")
    assert captured[-1] == "sk-cli"
    assert secret_calls == []

    with pytest.raises(ConfigError):
        build_llm_client(cfg, api_key_override="   ")
    assert secret_calls == []

    build_llm_client(cfg)
    assert captured[-1] == "sk-env"
    assert secret_calls == []

    monkeypatch.setenv("PAPER_REVIEW_LLM_API_KEY", "   ")
    build_llm_client(cfg)
    assert captured[-1] == "sk-secret"
    assert secret_calls == ["llm.api_key"]

    monkeypatch.delenv("PAPER_REVIEW_LLM_API_KEY")
    build_llm_client(cfg)
    assert captured[-1] == "sk-secret"
    assert len(secret_calls) == 2

    monkeypatch.setattr(pipeline, "get_secret", lambda name: None)
    with pytest.raises(ConfigError) as exc_info:
        build_llm_client(cfg)
    message = str(exc_info.value)
    assert "config set-key llm.api_key" in message
    assert "PAPER_REVIEW_LLM_API_KEY" in message


def test_build_cloud_extractors_env_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MINERU_API_KEY / PADDLE_OCR_API 环境变量可构造对应抽取器。"""
    monkeypatch.setattr(keyring, "get_password", lambda s, n: None)
    for name in (
        "MINERU_API_TOKEN",
        "PADDLEOCR_API_KEY",
        "PADDLE_OCR_URL",
        "PADDLE_OCR_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MINERU_API_KEY", "mineru-env-token")
    monkeypatch.setenv("PADDLE_OCR_API", "paddle-env-key")
    extractors = build_cloud_extractors(_cfg())
    assert set(extractors) == {"mineru", "paddleocr"}
    assert isinstance(extractors["mineru"], MinerUApiExtractor)
    assert isinstance(extractors["paddleocr"], PaddleOcrApiExtractor)


def test_build_cloud_extractors_skips_missing_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """build_cloud_extractors 仅为有凭据的后端创建抽取器。"""
    secrets: dict[str, str | None] = {
        "ocr.mineru.token": "mineru-token",
        "ocr.paddleocr.api_key": None,
    }
    monkeypatch.setattr(
        pipeline,
        "get_secret",
        lambda name: secrets[name],
    )
    extractors = build_cloud_extractors(_cfg())
    assert set(extractors) == {"mineru"}
    assert isinstance(extractors["mineru"], MinerUApiExtractor)

    secrets["ocr.mineru.token"] = None
    assert build_cloud_extractors(_cfg()) == {}

    secrets["ocr.paddleocr.api_key"] = "paddle-key"
    extractors = build_cloud_extractors(_cfg())
    assert set(extractors) == {"paddleocr"}


def test_cloud_order_contract() -> None:
    """cloud_order 按主后端与降级后端规则生成顺序。"""
    assert cloud_order(_cfg()) == ["mineru", "paddleocr"]
    assert cloud_order(_cfg(fallback="")) == ["mineru"]
    assert cloud_order(_cfg(fallback="mineru")) == ["mineru"]
    assert cloud_order(_cfg(cloud_provider="paddleocr", fallback="mineru")) == [
        "paddleocr",
        "mineru",
    ]


def test_directory_data_documents_not_extracted(tmp_path: Path) -> None:
    """目录模式发现的 SI 数据文件不进入抽取与审查流程。"""
    root = tmp_path / "papers"
    pdf_path = root / "paper.pdf"
    sha256 = _write_pdf(pdf_path, _factory.single_column_pdf())
    (root / "seed42.xlsx").write_bytes(b"fake-xlsx")
    (root / "values.csv").write_text("value\n0.1\n", encoding="utf-8")
    (root / "notes.txt").write_text("0.1 0.2\n", encoding="utf-8")
    out_root = tmp_path / "reports"
    client, requests = _make_client()
    emitter, stream = _new_emitter()
    summary = run_review(
        [root],
        cfg=_cfg(),
        prompt=_PROMPT,
        output_dir=out_root,
        cache_root=tmp_path / "cache",
        llm_client=client,
        cloud_extractors={},
        emit=emitter,
    )
    assert summary.ok_count == 1
    assert len(requests) == 1
    events = _events(stream)
    extract_started = [
        event for event in events if event["event"] == "extract_started"
    ]
    assert [event["file"] for event in extract_started] == ["paper.pdf"]
    paper_started = next(
        event for event in events if event["event"] == "paper_started"
    )
    assert paper_started["files"] == ["paper.pdf"]
    paper_id = summary.outcomes[0].paper_id
    report_dir = out_root / paper_id
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert data["paper"]["documents"] == [
        {"file": "paper.pdf", "role": "main", "sha256": sha256},
    ]
    assert len(data["run"]["extraction"]) == 1
    assert data["run"]["extraction"][0]["file"] == "paper.pdf"


def _multi_page_text_pdf(pages: int) -> bytes:
    """生成指定页数、每页有足够文本的合成 PDF。

    Args:
        pages: 页数。

    Returns:
        PDF 字节。
    """
    specs = []
    for n in range(1, pages + 1):
        specs.append(
            _factory.PageSpec(
                ops=(
                    _factory.TextOp(
                        72, 720, f"Page {n} first line enough text."
                    ),
                    _factory.TextOp(72, 704, f"Page {n} second line here."),
                )
            )
        )
    return _factory.build_pdf(specs)


def test_vision_disabled_keeps_text_only_request_and_run_meta(
    tmp_path: Path,
) -> None:
    """Vision 关闭时请求仍为纯文本字符串，run_meta 无 vision 字段。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _factory.single_column_pdf())
    out_root = tmp_path / "reports"
    cache_root = tmp_path / "cache"
    client, requests = _make_client()
    summary = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=False),
        prompt=_PROMPT,
        output_dir=out_root,
        cache_root=cache_root,
        llm_client=client,
        cloud_extractors={},
    )
    assert summary.ok_count == 1
    assert len(requests) == 1
    body = json.loads(requests[0].content.decode("utf-8"))
    assert isinstance(body["messages"][1]["content"], str)
    assert "image_url" not in requests[0].content.decode("utf-8")
    report_dir = summary.outcomes[0].report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert "vision" not in data["run"]
    assert not (cache_root / "render").exists()


def test_vision_enabled_sends_image_parts_and_records_run_meta(
    tmp_path: Path,
) -> None:
    """Vision 开启时请求含 image_url（base64 PNG），run_meta 记录视觉参数。"""
    pdf_path = tmp_path / "paper.pdf"
    sha256 = _write_pdf(pdf_path, _factory.single_column_pdf())
    out_root = tmp_path / "reports"
    cache_root = tmp_path / "cache"
    client, requests = _make_client()
    summary = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=True, vision_dpi=150),
        prompt=_PROMPT,
        output_dir=out_root,
        cache_root=cache_root,
        llm_client=client,
        cloud_extractors={},
    )
    assert summary.ok_count == 1
    assert len(requests) == 1
    body = json.loads(requests[0].content.decode("utf-8"))
    content = body["messages"][1]["content"]
    assert isinstance(content, list)
    image_parts = [part for part in content if part.get("type") == "image_url"]
    assert len(image_parts) == 1
    url = image_parts[0]["image_url"]["url"]
    assert url.startswith("data:image/png;base64,")
    import base64

    png = base64.b64decode(url.split(",", 1)[1])
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    width, height = __import__("struct").unpack(">II", png[16:24])
    assert (width, height) == (1275, 1651)
    report_dir = summary.outcomes[0].report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    vision = data["run"]["vision"]
    assert vision["enabled"] is True
    assert vision["dpi"] == 150
    assert vision["max_images_per_request"] == 8
    assert vision["images"] == 1
    assert vision["batches"] == [{"document": "paper.pdf", "pages": [1]}]
    assert vision["render"][0]["file"] == "paper.pdf"
    assert vision["render"][0]["cache_hit"] is False
    assert vision["render"][0]["images"] == 1
    assert vision["warnings"] == []
    assert (cache_root / "render" / sha256).is_dir()

    second = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=True, vision_dpi=150),
        prompt=_PROMPT,
        output_dir=tmp_path / "reports2",
        cache_root=cache_root,
        llm_client=client,
        cloud_extractors={},
    )
    report2 = second.outcomes[0].report_dir
    assert report2 is not None
    data2 = json.loads((report2 / "report.json").read_text(encoding="utf-8"))
    assert data2["run"]["vision"]["render"][0]["cache_hit"] is True


def test_vision_render_cache_isolated_by_dpi(tmp_path: Path) -> None:
    """同一 PDF 切换 DPI 后不命中旧渲染缓存。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _factory.single_column_pdf())
    cache_root = tmp_path / "cache"
    client, _requests = _make_client()
    first = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=True, vision_dpi=150),
        prompt=_PROMPT,
        output_dir=tmp_path / "out150",
        cache_root=cache_root,
        llm_client=client,
        cloud_extractors={},
    )
    report150 = first.outcomes[0].report_dir
    assert report150 is not None
    data150 = json.loads(
        (report150 / "report.json").read_text(encoding="utf-8")
    )
    assert data150["run"]["vision"]["render"][0]["cache_hit"] is False
    second = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=True, vision_dpi=100),
        prompt=_PROMPT,
        output_dir=tmp_path / "out100",
        cache_root=cache_root,
        llm_client=client,
        cloud_extractors={},
    )
    report100 = second.outcomes[0].report_dir
    assert report100 is not None
    data100 = json.loads(
        (report100 / "report.json").read_text(encoding="utf-8")
    )
    assert data100["run"]["vision"]["render"][0]["cache_hit"] is False
    assert data100["run"]["vision"]["dpi"] == 100
    render_root = cache_root / "render"
    assert len(list(render_root.iterdir())) == 1
    assert len(list(next(render_root.iterdir()).iterdir())) == 2


def test_vision_enabled_batches_over_max_images_with_map_reduce(
    tmp_path: Path,
) -> None:
    """9 页文档按 ≤8 图分批：2 次审查请求 + 1 次无图合并。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _multi_page_text_pdf(9))
    chunk_bodies: list[dict[str, Any]] = []
    merge_bodies: list[dict[str, Any]] = []

    from paper_ethical_reviewer.llm.review import MERGE_SYSTEM_PROMPT

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        if body["messages"][0]["content"] == MERGE_SYSTEM_PROMPT:
            merge_bodies.append(body)
            return _chat_response(_REVIEW_CONTENT)
        chunk_bodies.append(body)
        return _chat_response(
            json.dumps(
                {
                    "verdict": {"risk_level": "low", "summary": "部分"},
                    "issues": [],
                    "limitations": [],
                },
                ensure_ascii=False,
            )
        )

    client, _requests = _make_client(handler)
    summary = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=True, vision_dpi=150, max_images=8),
        prompt=_PROMPT,
        output_dir=tmp_path / "out",
        cache_root=tmp_path / "cache",
        llm_client=client,
        cloud_extractors={},
    )
    assert summary.ok_count == 1
    assert len(chunk_bodies) == 2
    assert len(merge_bodies) == 1
    sizes: list[int] = []
    for index, body in enumerate(chunk_bodies, start=1):
        content = body["messages"][1]["content"]
        assert isinstance(content, list)
        sizes.append(
            sum(1 for part in content if part.get("type") == "image_url")
        )
        text = "".join(
            part["text"] for part in content if part.get("type") == "text"
        )
        assert "## 批次上下文" in text
        assert f"属第 {index}/2 批" in text
        assert "共 9 页" in text
        assert "其余页由其他批次覆盖" in text
        assert "本批 limitations 只写本批材料/能力边界" in text
        assert "## 全局上下文" in text
    assert sizes == [8, 1]
    merge_content = merge_bodies[0]["messages"][1]["content"]
    assert isinstance(merge_content, str)
    assert "## 分批覆盖信息" in merge_content
    assert "paper.pdf：第 1–9 页（该文档共 9 页，已覆盖全部页面）" in (
        merge_content
    )
    assert "上述页集并集已覆盖全部文档的所有页面（全篇覆盖）。" in (
        merge_content
    )
    report_dir = summary.outcomes[0].report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    run = data["run"]
    assert run["mode"] == "map-reduce"
    assert run["vision"]["images"] == 9
    assert run["vision"]["batches"] == [
        {"document": "paper.pdf", "pages": list(range(1, 9))},
        {"document": "paper.pdf", "pages": [9]},
    ]
    assert run["map_reduce"]["batch_text_pages"] == [
        {"document": "paper.pdf", "pages": list(range(1, 9))},
        {"document": "paper.pdf", "pages": [9]},
    ]
    assert run["map_reduce"]["global_context_chars"] > 0
    assert run["map_reduce"]["slice_version"] == "task043-global-context-v1"


def _body_has_image_parts(body: dict[str, Any]) -> bool:
    """判断请求体 user content 是否含 image_url 内容部分。

    Args:
        body: 请求体 JSON 字典。

    Returns:
        含图像内容部分时返回 True。
    """
    content = body["messages"][1]["content"]
    return isinstance(content, list) and any(
        isinstance(part, dict) and part.get("type") == "image_url"
        for part in content
    )


def test_vision_rejection_400_falls_back_to_text_once(tmp_path: Path) -> None:
    """端点 400 拒图时自动回退纯文本重试一次并记录 limitations。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _factory.single_column_pdf())
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        bodies.append(body)
        if _body_has_image_parts(body):
            return httpx.Response(
                400,
                json={
                    "error": {
                        "message": (
                            "The image or video data is invalid. "
                            "Please check the file, URL, or base64 encoding."
                        )
                    }
                },
            )
        return _chat_response()

    client, _requests = _make_client(handler)
    summary = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=True, vision_dpi=150),
        prompt=_PROMPT,
        output_dir=tmp_path / "out",
        cache_root=tmp_path / "cache",
        llm_client=client,
        cloud_extractors={},
    )
    assert summary.ok_count == 1
    assert len(bodies) == 2
    assert _body_has_image_parts(bodies[0])
    assert not _body_has_image_parts(bodies[1])
    assert isinstance(bodies[1]["messages"][1]["content"], str)
    assert "response_format" in bodies[1]
    report_dir = summary.outcomes[0].report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert data["verdict"]["risk_level"] == "low"
    assert len(data["issues"]) == 1
    assert any(
        "HTTP 400" in item and "纯文本" in item and "图像视觉核查未执行" in item
        for item in data["limitations"]
    )
    vision = data["run"]["vision"]
    assert vision["images"] == 0
    assert vision["batches"] == []
    assert vision["render"][0]["images"] == 1
    assert "HTTP 400" in vision["fallback"]


def test_vision_rejection_413_falls_back_to_text_once(tmp_path: Path) -> None:
    """端点 413 拒图时同样自动回退纯文本一次。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _factory.single_column_pdf())
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        bodies.append(body)
        if _body_has_image_parts(body):
            return httpx.Response(413, text="payload too large")
        return _chat_response()

    client, _requests = _make_client(handler)
    summary = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=True, vision_dpi=150),
        prompt=_PROMPT,
        output_dir=tmp_path / "out",
        cache_root=tmp_path / "cache",
        llm_client=client,
        cloud_extractors={},
    )
    assert summary.ok_count == 1
    assert len(bodies) == 2
    assert not _body_has_image_parts(bodies[1])
    report_dir = summary.outcomes[0].report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert any("HTTP 413" in item for item in data["limitations"])


def test_vision_rejection_in_map_reduce_falls_back_to_text_single_call(
    tmp_path: Path,
) -> None:
    """map-reduce 首批拒图后回退纯文本，按现行流程单次完成。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _multi_page_text_pdf(9))
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        bodies.append(body)
        if _body_has_image_parts(body):
            return httpx.Response(
                400, json={"error": {"message": "image input not supported"}}
            )
        return _chat_response()

    client, _requests = _make_client(handler)
    summary = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=True, vision_dpi=150, max_images=8),
        prompt=_PROMPT,
        output_dir=tmp_path / "out",
        cache_root=tmp_path / "cache",
        llm_client=client,
        cloud_extractors={},
    )
    assert summary.ok_count == 1
    assert len(bodies) == 2
    assert _body_has_image_parts(bodies[0])
    assert not _body_has_image_parts(bodies[1])
    report_dir = summary.outcomes[0].report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert data["run"]["mode"] == "single"
    assert data["run"]["vision"]["batches"] == []
    assert any("纯文本" in item for item in data["limitations"])


def test_finish_length_empty_with_vision_does_not_trigger_vision_fallback(
    tmp_path: Path,
) -> None:
    """finish=length 空正文按长度预算重试，不误触发纯文本回退。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _factory.single_column_pdf())
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": ""},
                        "finish_reason": "length",
                    }
                ],
                "model": "test-model",
                "usage": {
                    "prompt_tokens": 11,
                    "completion_tokens": 7,
                },
            },
        )

    client, _requests = _make_client(handler)
    summary = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=True, vision_dpi=150),
        prompt=_PROMPT,
        output_dir=tmp_path / "out",
        cache_root=tmp_path / "cache",
        llm_client=client,
        cloud_extractors={},
    )
    assert summary.ok_count == 0
    outcome = summary.outcomes[0]
    assert outcome.status == "failed"
    assert outcome.error is not None
    assert "生成预算耗尽" in outcome.error
    assert len(bodies) == 2
    assert all(_body_has_image_parts(body) for body in bodies)
    assert bodies[1]["max_tokens"] >= 6000


def test_vision_disabled_rejection_fails_without_text_fallback(
    tmp_path: Path,
) -> None:
    """Vision 关闭时请求失败不触发纯文本回退，仅发一次请求。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _factory.single_column_pdf())
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            400, json={"error": {"message": "image input not supported"}}
        )

    client, _requests = _make_client(handler)
    summary = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=False),
        prompt=_PROMPT,
        output_dir=tmp_path / "out",
        cache_root=tmp_path / "cache",
        llm_client=client,
        cloud_extractors={},
    )
    assert summary.ok_count == 0
    assert len(bodies) == 1


def test_text_map_reduce_injects_batch_context_and_merge_union(
    tmp_path: Path,
) -> None:
    """文本-only map-reduce 同样注入批上下文与 merge 页集并集。"""
    from paper_ethical_reviewer.llm.review import MERGE_SYSTEM_PROMPT

    pdf_path = tmp_path / "paper.pdf"
    specs = []
    for page_no in range(1, 9):
        ops = tuple(
            _factory.TextOp(
                72,
                760 - line * 14,
                f"Page {page_no} line {line} " + "content " * 6 + "end.",
            )
            for line in range(10)
        )
        specs.append(_factory.PageSpec(ops=ops))
    _write_pdf(pdf_path, _factory.build_pdf(specs))
    chunk_bodies: list[dict[str, Any]] = []
    merge_bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        if body["messages"][0]["content"] == MERGE_SYSTEM_PROMPT:
            merge_bodies.append(body)
            return _chat_response(_REVIEW_CONTENT)
        chunk_bodies.append(body)
        return _chat_response(
            json.dumps(
                {
                    "verdict": {"risk_level": "low", "summary": "部分"},
                    "issues": [],
                    "limitations": [],
                },
                ensure_ascii=False,
            )
        )

    client, _requests = _make_client(handler)
    cfg = _cfg(vision_enabled=False)
    cfg.llm.context_window = 5250
    summary = run_review(
        [pdf_path],
        cfg=cfg,
        prompt=_PROMPT,
        output_dir=tmp_path / "out",
        cache_root=tmp_path / "cache",
        llm_client=client,
        cloud_extractors={},
    )
    assert summary.ok_count == 1
    assert len(chunk_bodies) >= 2
    assert len(merge_bodies) == 1
    for index, body in enumerate(chunk_bodies, start=1):
        text = body["messages"][1]["content"]
        assert isinstance(text, str)
        assert "## 批次上下文" in text
        assert f"属第 {index}/{len(chunk_bodies)} 批" in text
        assert "共 8 页" in text
        assert "其余页由其他批次覆盖" in text
        assert "合并阶段将汇总全篇" in text
        assert "## 全局上下文" in text
    merge_content = merge_bodies[0]["messages"][1]["content"]
    assert isinstance(merge_content, str)
    assert "## 全局上下文" in merge_content
    assert "跨批矛盾核对" in merge_content
    assert "## 分批覆盖信息" in merge_content
    assert "paper.pdf：第 1–8 页（该文档共 8 页，已覆盖全部页面）" in (
        merge_content
    )
    assert "不得原样保留" in merge_content
    assert "跨部分一致性受限" in merge_content
    report_dir = summary.outcomes[0].report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert data["run"]["mode"] == "map-reduce"
    assert len(data["run"]["map_reduce"]["batch_text_pages"]) == len(
        chunk_bodies
    )
    assert data["run"]["map_reduce"]["global_context_chars"] > 0
