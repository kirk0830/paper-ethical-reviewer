"""长论文后端稳定性集成测试：部分交付、全批失败、检查点、缓存与证书。"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import keyring
import pytest
from typer.testing import CliRunner

from paper_ethical_reviewer import cli, pipeline
from paper_ethical_reviewer.certificate import encrypt_payload
from paper_ethical_reviewer.config import AppConfig
from paper_ethical_reviewer.env_overrides import (
    ENV_CACHE_DIR,
    ENV_LLM_API_KEY,
    ENV_LLM_BASE_URL,
    ENV_LLM_MODEL,
    ENV_LLM_REASONING_EFFORT,
)
from paper_ethical_reviewer.events import EventEmitter
from paper_ethical_reviewer.llm import LlmClient
from paper_ethical_reviewer.llm.review import MERGE_SYSTEM_PROMPT
from paper_ethical_reviewer.pipeline import (
    PaperOutcome,
    RunSummary,
    run_review,
)

pytestmark = pytest.mark.integration

runner = CliRunner()
_PROMPT = "审查标准文本"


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


def _multi_page_pdf(pages: int) -> bytes:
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


def _cfg(
    *,
    vision_enabled: bool = False,
    max_images: int = 8,
) -> AppConfig:
    """构造测试配置。

    Args:
        vision_enabled: 视觉开关。
        max_images: 单请求图像上限。

    Returns:
        AppConfig 实例。
    """
    return AppConfig(
        llm={
            "base_url": "https://api.example.com/v1",
            "model": "test-model",
            "reasoning_effort": "high",
        },
        ocr={"mode": "local"},
        vision={
            "enabled": vision_enabled,
            "dpi": 150,
            "max_images_per_request": max_images,
        },
    )


def _result_json(
    *,
    summary: str = "部分",
    issues: list[dict[str, Any]] | None = None,
    limitations: list[str] | None = None,
) -> str:
    """构造合法审查 JSON。

    Args:
        summary: 总结。
        issues: 问题列表。
        limitations: 局限列表。

    Returns:
        JSON 字符串。
    """
    return json.dumps(
        {
            "verdict": {"risk_level": "low", "summary": summary},
            "issues": issues or [],
            "limitations": limitations or [],
        },
        ensure_ascii=False,
    )


def _issue(title: str) -> dict[str, Any]:
    """构造合法问题字典。

    Args:
        title: 问题标题。

    Returns:
        问题字典。
    """
    return {
        "category": "data",
        "severity": "major",
        "evidence_grade": "B",
        "title": title,
        "description": "问题描述",
        "evidence": [
            {"document": "paper.pdf", "location": "p.1", "quote": "Page 1"}
        ],
        "rationale": "理由",
        "suggestion": "建议",
    }


def _chat_response(
    content: str,
    *,
    prompt_tokens: int = 11,
    completion_tokens: int = 7,
) -> httpx.Response:
    """构造成功的 chat 响应。

    Args:
        content: 返回内容。
        prompt_tokens: 输入 token。
        completion_tokens: 输出 token。

    Returns:
        HTTP 200 响应。
    """
    return httpx.Response(
        200,
        json={
            "choices": [
                {
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
            "model": "test-model",
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
            },
        },
    )


def _body(request: httpx.Request) -> dict[str, Any]:
    """解析请求体。

    Args:
        request: HTTP 请求。

    Returns:
        请求体字典。
    """
    return json.loads(request.content.decode("utf-8"))


def _is_merge(body: dict[str, Any]) -> bool:
    """判断请求是否为合并调用。

    Args:
        body: 请求体字典。

    Returns:
        是否合并请求。
    """
    return body["messages"][0]["content"] == MERGE_SYSTEM_PROMPT


def _user_text(body: dict[str, Any]) -> str:
    """拼接 user 消息中的全部文本。

    Args:
        body: 请求体字典。

    Returns:
        文本内容。
    """
    content = body["messages"][1]["content"]
    if isinstance(content, str):
        return content
    return "".join(
        part.get("text", "")
        for part in content
        if isinstance(part, dict) and part.get("type") == "text"
    )


def _make_client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    model: str = "test-model",
) -> LlmClient:
    """构造带 MockTransport 的客户端。

    Args:
        handler: MockTransport 处理函数。
        model: 模型名。

    Returns:
        LlmClient 实例。
    """
    return LlmClient(
        "https://api.example.com/v1",
        "sk-test-secret",
        model,
        transport=httpx.MockTransport(handler),
        sleep=lambda _seconds: None,
        max_retries=0,
    )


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


def test_partial_delivery_writes_report_and_marks_failed(
    tmp_path: Path,
) -> None:
    """某批 HTTP 500 失败其余成功 → 部分报告、run.partial、事件顺序。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _multi_page_pdf(9))
    out_root = tmp_path / "out"
    cache_root = tmp_path / "cache"

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            return _chat_response(_result_json(summary="合并"))
        text = _user_text(body)
        if "Page 9" in text:
            return httpx.Response(500, json={"error": "server down"})
        return _chat_response(
            _result_json(summary="部分", issues=[_issue("批问题")])
        )

    emitter, stream = _new_emitter()
    summary = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=True, max_images=8),
        prompt=_PROMPT,
        output_dir=out_root,
        cache_root=cache_root,
        llm_client=_make_client(handler),
        cloud_extractors={},
        emit=emitter,
    )
    assert summary.ok_count == 0
    assert summary.failed_count == 1
    outcome = summary.outcomes[0]
    assert outcome.status == "failed"
    assert outcome.report_dir is not None
    assert outcome.error is not None
    report_dir = outcome.report_dir
    assert (report_dir / "report.json").is_file()
    assert (report_dir / "report.md").is_file()
    assert (report_dir / "llm_raw.txt").is_file()
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert data["schema_version"] == "1.1"
    assert data["run"]["partial"] is True
    map_reduce = data["run"]["map_reduce"]
    assert map_reduce["planned_batches"] == 2
    assert map_reduce["completed_batches"] == 1
    assert map_reduce["failed_batches"][0]["pages"] == [9]
    assert map_reduce["failed_batches"][0]["document"] == "paper.pdf"
    assert any(
        "未纳入合并" in item and "Page" not in item
        for item in data["limitations"]
    )
    assert any("paper.pdf 第 9 页" in item for item in data["limitations"])
    markdown = (report_dir / "report.md").read_text(encoding="utf-8")
    assert "> ⚠️ 部分审查报告：" in markdown
    events = _events(stream)
    names = [item["event"] for item in events]
    failed_batches = [
        item for item in events if item["event"] == "batch_finished"
    ]
    assert [item["status"] for item in failed_batches] == ["ok", "failed"]
    failed_idx = names.index("batch_finished", 0)
    assert failed_idx >= 0
    assert names.index("merge_started") > names.index("llm_plan")
    assert names.index("report_written") < names.index("paper_failed")
    assert "paper_finished" not in names
    paper_failed = [item for item in events if item["event"] == "paper_failed"]
    assert paper_failed[0]["partial"] is True
    assert paper_failed[0]["report_dir"] == str(report_dir)
    assert names[-2:] == ["paper_failed", "run_finished"]
    run_finished = events[-1]
    assert run_finished["failed"] == 1
    assert run_finished["ok"] == 0


def test_all_batches_failed_writes_llm_raw_only(tmp_path: Path) -> None:
    """全部批失败 → 仅写 llm_raw.txt、paper_failed(partial=False)、无报告。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _multi_page_pdf(2))
    out_root = tmp_path / "out"
    bad = (
        '{"verdict":{"risk_level":"low","summary":"x"},'
        '"issues":[{"category":"数据","severity":"cri'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            return _chat_response(_result_json(summary="不应调用"))
        return _chat_response(bad)

    emitter, stream = _new_emitter()
    summary = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=True, max_images=1),
        prompt=_PROMPT,
        output_dir=out_root,
        cache_root=tmp_path / "cache",
        llm_client=_make_client(handler),
        cloud_extractors={},
        emit=emitter,
    )
    outcome = summary.outcomes[0]
    assert outcome.status == "failed"
    assert outcome.report_dir is None
    assert outcome.error is not None
    report_dir = out_root / outcome.paper_id
    assert not (report_dir / "report.json").exists()
    assert not (report_dir / "report.md").exists()
    raw_path = report_dir / "llm_raw.txt"
    assert raw_path.is_file()
    assert bad in raw_path.read_text(encoding="utf-8")
    events = _events(stream)
    names = [item["event"] for item in events]
    assert "report_written" not in names
    assert "paper_finished" not in names
    failed = [item for item in events if item["event"] == "paper_failed"]
    assert failed[0]["partial"] is False
    assert "error" in failed[0]


def test_merge_llm_error_pipeline_succeeds_with_fallback(
    tmp_path: Path,
) -> None:
    """合并调用 HTTP 500 时回退确定性合并，整篇仍成功并记录告警。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _multi_page_pdf(2))

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            return httpx.Response(500, json={"error": "down"})
        return _chat_response(
            _result_json(summary="部分", issues=[_issue("问题")])
        )

    summary = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=True, max_images=1),
        prompt=_PROMPT,
        output_dir=tmp_path / "out",
        cache_root=tmp_path / "cache",
        llm_client=_make_client(handler),
        cloud_extractors={},
    )
    outcome = summary.outcomes[0]
    assert outcome.status == "ok"
    report_dir = outcome.report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert any("兜底" in item for item in data["limitations"])
    assert data["run"]["mode"] == "map-reduce"
    assert data.get("partial") is not True


def test_pipeline_checkpoint_resume_uses_cache_dir(
    tmp_path: Path,
) -> None:
    """流程首轮第 2 批失败，第二轮同缓存目录命中第 1/3 批检查点。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _multi_page_pdf(3))
    cache_root = tmp_path / "cache"
    cfg = _cfg(vision_enabled=True, max_images=1)

    def first_handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        if _is_merge(body):
            return _chat_response(_result_json(summary="首轮合并"))
        if "Page 2" in _user_text(body):
            return httpx.Response(500, json={"error": "down"})
        return _chat_response(_result_json(summary="部分"))

    first_summary = run_review(
        [pdf_path],
        cfg=cfg,
        prompt=_PROMPT,
        output_dir=tmp_path / "out1",
        cache_root=cache_root,
        llm_client=_make_client(first_handler),
        cloud_extractors={},
    )
    assert first_summary.outcomes[0].status == "failed"
    checkpoint_dir = cache_root / "review_batches"
    assert len(list(checkpoint_dir.glob("*.json"))) == 2

    requests_second: list[dict[str, Any]] = []

    def second_handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        requests_second.append(body)
        if _is_merge(body):
            return _chat_response(_result_json(summary="二次合并"))
        return _chat_response(_result_json(summary="补跑"))

    emitter, stream = _new_emitter()
    second_summary = run_review(
        [pdf_path],
        cfg=cfg,
        prompt=_PROMPT,
        output_dir=tmp_path / "out2",
        cache_root=cache_root,
        llm_client=_make_client(second_handler),
        cloud_extractors={},
        emit=emitter,
    )
    assert second_summary.outcomes[0].status == "ok"
    assert len(requests_second) == 2
    assert _is_merge(requests_second[0]) is False
    assert "Page 2" in _user_text(requests_second[0])
    assert sum(1 for body in requests_second if _is_merge(body)) == 1
    events = _events(stream)
    cached = [
        item
        for item in events
        if item["event"] == "batch_finished" and item["status"] == "cached"
    ]
    assert len(cached) == 2
    report_dir = second_summary.outcomes[0].report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    map_reduce = data["run"]["map_reduce"]
    assert map_reduce["cache_hits"] == 2
    assert map_reduce["cached_tokens"] > 0
    assert data["run"]["usage"]["prompt_tokens"] == 22
    assert data["run"]["usage"]["completion_tokens"] == 14


def test_context_limit_error_400_keeps_vision_and_splits(
    tmp_path: Path,
) -> None:
    """视觉批遇 400 上下文超长走二分，不触发整篇去图纯文本回退。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _multi_page_pdf(9))
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        bodies.append(body)
        if _is_merge(body):
            return _chat_response(_result_json(summary="合并"))
        content = body["messages"][1]["content"]
        if isinstance(content, str):
            return _chat_response(_result_json(summary="纯文本"))
        image_parts = sum(
            1
            for part in content
            if isinstance(part, dict) and part.get("type") == "image_url"
        )
        if image_parts > 4:
            return httpx.Response(
                400,
                json={"error": {"message": "maximum context length exceeded"}},
            )
        return _chat_response(_result_json(summary="部分"))

    summary = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=True, max_images=8),
        prompt=_PROMPT,
        output_dir=tmp_path / "out",
        cache_root=tmp_path / "cache",
        llm_client=_make_client(handler),
        cloud_extractors={},
    )
    assert summary.outcomes[0].status == "ok"
    report_dir = summary.outcomes[0].report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert data["run"]["vision"]["batches"]
    assert "fallback" not in data["run"]["vision"]
    chunk_bodies = [body for body in bodies if not _is_merge(body)]
    # 400 触发 response_format 逐级降级（json_schema → json_object →
    # 不传），失败批多一次降级重发。
    assert len(chunk_bodies) == 6


def test_cli_partial_outcome_exit_1_and_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CLI 部分完成篇退出码 1 并打印 [部分完成] 摘要行。"""
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        "[llm]\n"
        'base_url = "https://api.example.com/v1"\n'
        'model = "test-model"\n'
        "[paths]\n"
        f'output_dir = "{(tmp_path / "reports").as_posix()}"\n',
        encoding="utf-8",
    )
    pdf = tmp_path / "dummy.pdf"
    pdf.write_bytes(_multi_page_pdf(1))
    report_dir = tmp_path / "out" / "pid_partial"
    monkeypatch.setattr(
        cli,
        "build_llm_client",
        lambda cfg, *, api_key_override=None: "FAKE-CLIENT",
    )

    def fake_run_review(paths: Any, **kwargs: Any) -> RunSummary:
        return RunSummary(
            (
                PaperOutcome(
                    paper_id="pid_partial",
                    status="failed",
                    report_dir=report_dir,
                    error="部分批次审查失败，未覆盖：paper.pdf 第 9 页",
                ),
            )
        )

    monkeypatch.setattr(cli, "run_review", fake_run_review)
    result = runner.invoke(
        cli.app,
        ["review", str(pdf), "--config", str(cfg_path), "--prompt", "标准"],
    )
    assert result.exit_code == 1
    assert (
        f"[部分完成] pid_partial（存在未覆盖页，详见报告）-> {report_dir}"
        in result.stdout
    )
    assert "失败 1 篇" in result.stdout


def test_cli_review_help_lists_cert_and_cache_dir() -> None:
    """审查 --help 与抽取 --help 列出 --cert/--cache-dir。"""
    review_help = runner.invoke(cli.app, ["review", "--help"])
    assert review_help.exit_code == 0
    assert "--cert" in review_help.stdout
    assert "--cache-dir" in review_help.stdout
    extract_help = runner.invoke(cli.app, ["extract", "--help"])
    assert extract_help.exit_code == 0
    assert "--cache-dir" in extract_help.stdout


@pytest.fixture
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """清除环境变量并禁止访问真实 keyring。"""

    def fail(*args: object, **kwargs: object) -> None:
        raise AssertionError("测试不得访问真实 keyring")

    monkeypatch.setattr(keyring, "get_password", fail)
    monkeypatch.setattr(keyring, "set_password", fail)
    monkeypatch.setattr(keyring, "delete_password", fail)
    for name in (
        "OPENAI_API_KEY",
        "PARATERA_QIAO_API",
        "PARATERA_MAAS_URL",
        "MINERU_API_TOKEN",
        "MINERU_API_KEY",
        "PADDLEOCR_API_KEY",
        "PADDLE_OCR_API",
        "PADDLE_OCR_URL",
        "PADDLE_OCR_MODEL",
        ENV_LLM_BASE_URL,
        ENV_LLM_API_KEY,
        ENV_LLM_MODEL,
        ENV_LLM_REASONING_EFFORT,
        ENV_CACHE_DIR,
        "PAPER_REVIEW_OCR_MINERU_TOKEN",
        "PAPER_REVIEW_OCR_PADDLEOCR_API_KEY",
        "PAPER_REVIEW_OCR_PADDLEOCR_URL",
        "PAPER_REVIEW_OCR_PADDLEOCR_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)


def _write_cfg(tmp_path: Path, *, ocr_mode: str = "local") -> Path:
    """写入测试配置。

    Args:
        tmp_path: 临时目录。
        ocr_mode: OCR 模式。

    Returns:
        配置文件路径。
    """
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        "[llm]\n"
        'base_url = "https://cfg.example/v1"\n'
        'model = "cfg-model"\n'
        'reasoning_effort = ""\n'
        "\n[ocr]\n"
        f'mode = "{ocr_mode}"\n'
        "\n[paths]\n"
        f'output_dir = "{(tmp_path / "reports").as_posix()}"\n'
        f'cache_dir = "{(tmp_path / "cfg-cache").as_posix()}"\n',
        encoding="utf-8",
    )
    return cfg_path


def _fake_cert_payload() -> dict[str, Any]:
    """构造假证书载荷（全部为测试假值）。

    Returns:
        证书载荷字典。
    """
    return {
        "schema": 1,
        "llm": {
            "base_url": "https://cert.example/v1",
            "api_key": "sk-cert-fake-123",
            "models": [],
            "selected_model": "cert-model",
            "selected_effort": "high",
            "selected_context_window": "400K",
        },
        "ocr": {
            "mode": "always",
            "cloud_provider": "mineru",
            "fallback_provider": "paddleocr",
            "mineru": {"token": "cert-mineru-fake"},
            "paddleocr": {
                "api_key": "cert-paddle-fake",
                "url": "https://paddle.example/jobs",
                "model": "PaddleOCR-Cert",
            },
        },
    }


def test_cli_cache_dir_priority(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    _clean_env: None,
) -> None:
    """缓存目录优先级：--cache-dir > PAPER_REVIEW_CACHE > config。"""
    cfg_path = _write_cfg(tmp_path)
    pdf = tmp_path / "dummy.pdf"
    pdf.write_bytes(_multi_page_pdf(1))
    captured: dict[str, Any] = {}

    monkeypatch.setattr(
        cli,
        "build_llm_client",
        lambda cfg, *, api_key_override=None: "FAKE-CLIENT",
    )

    def fake_run_review(paths: Any, **kwargs: Any) -> RunSummary:
        captured["cache_root"] = kwargs["cache_root"]
        captured["cfg"] = kwargs["cfg"]
        return RunSummary(
            (
                PaperOutcome(
                    paper_id="pid",
                    status="ok",
                    report_dir=tmp_path / "out" / "pid",
                    error=None,
                ),
            )
        )

    monkeypatch.setattr(cli, "run_review", fake_run_review)

    def invoke(extra: list[str]) -> Any:
        return runner.invoke(
            cli.app,
            [
                "review",
                str(pdf),
                "--config",
                str(cfg_path),
                "--prompt",
                "标准",
                *extra,
            ],
        )

    result = invoke([])
    assert result.exit_code == 0
    assert captured["cache_root"] == tmp_path / "cfg-cache"

    monkeypatch.setenv(ENV_CACHE_DIR, str(tmp_path / "env-cache"))
    result = invoke([])
    assert result.exit_code == 0
    assert captured["cache_root"] == tmp_path / "env-cache"
    assert captured["cfg"].paths.cache_dir == str(tmp_path / "env-cache")

    result = invoke(["--cache-dir", str(tmp_path / "cli-cache")])
    assert result.exit_code == 0
    assert captured["cache_root"] == tmp_path / "cli-cache"
    assert captured["cfg"].paths.cache_dir == str(tmp_path / "cli-cache")


def test_cli_extract_cache_dir_applies(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    _clean_env: None,
) -> None:
    """抽取命令 --cache-dir 生效于抽取缓存根目录。"""
    cfg_path = _write_cfg(tmp_path, ocr_mode="local")
    pdf = tmp_path / "paper.pdf"
    pdf.write_bytes(_multi_page_pdf(1))
    cache_dir = tmp_path / "extract-cache"
    out_md = tmp_path / "paper.md"
    result = runner.invoke(
        cli.app,
        [
            "extract",
            str(pdf),
            "--config",
            str(cfg_path),
            "--out",
            str(out_md),
            "--cache-dir",
            str(cache_dir),
        ],
    )
    assert result.exit_code == 0, result.output
    assert (cache_dir / "extract").is_dir()
    assert out_md.is_file()


def test_cli_cert_injects_llm_and_ocr_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    _clean_env: None,
) -> None:
    """--cert 注入 LLM/OCR 配置与凭据；显式 --model 优先；不打印密钥。"""
    cfg_path = _write_cfg(tmp_path)
    pdf = tmp_path / "dummy.pdf"
    pdf.write_bytes(_multi_page_pdf(1))
    cert = tmp_path / "fake.cert"
    cert.write_bytes(encrypt_payload(_fake_cert_payload()))
    captured: dict[str, Any] = {}

    class _FakeLlmClient:
        """记录构造参数的假 LlmClient。"""

        def __init__(
            self,
            base_url: str,
            api_key: str,
            model: str,
            **kwargs: Any,
        ) -> None:
            captured["client"] = {
                "base_url": base_url,
                "api_key": api_key,
                "model": model,
                **kwargs,
            }

    monkeypatch.setattr(pipeline, "LlmClient", _FakeLlmClient)

    def fake_run_review(paths: Any, **kwargs: Any) -> RunSummary:
        captured["cfg"] = kwargs["cfg"]
        captured["ocr_overrides"] = kwargs.get("ocr_credential_overrides")
        return RunSummary(
            (
                PaperOutcome(
                    paper_id="pid",
                    status="ok",
                    report_dir=tmp_path / "out" / "pid",
                    error=None,
                ),
            )
        )

    monkeypatch.setattr(cli, "run_review", fake_run_review)
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(pdf),
            "--config",
            str(cfg_path),
            "--prompt",
            "标准",
            "--cert",
            str(cert),
        ],
    )
    assert result.exit_code == 0, result.output
    assert "sk-cert-fake-123" not in result.output
    assert "cert-mineru-fake" not in result.output
    client_args = captured["client"]
    assert client_args["base_url"] == "https://cert.example/v1"
    assert client_args["api_key"] == "sk-cert-fake-123"
    assert client_args["model"] == "cert-model"
    assert client_args["reasoning_effort"] == "high"
    run_cfg = captured["cfg"]
    assert run_cfg.llm.context_window == 400000
    seen_requests: list[httpx.Request] = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        return _chat_response(_result_json(summary="证书 mock 成功"))

    real_client = LlmClient(
        client_args["base_url"],
        client_args["api_key"],
        client_args["model"],
        reasoning_effort=str(client_args["reasoning_effort"]),
        transport=httpx.MockTransport(mock_handler),
        sleep=lambda _seconds: None,
    )
    response = real_client.chat([{"role": "user", "content": "ping"}])
    assert response.content
    assert (
        str(seen_requests[0].url) == "https://cert.example/v1/chat/completions"
    )
    assert (
        seen_requests[0].headers["Authorization"] == "Bearer sk-cert-fake-123"
    )
    sent = json.loads(seen_requests[0].content.decode("utf-8"))
    assert sent["model"] == "cert-model"
    assert sent["reasoning_effort"] == "high"
    assert run_cfg.ocr.mode == "always"
    assert run_cfg.ocr.cloud_provider == "mineru"
    assert run_cfg.ocr.fallback_provider == "paddleocr"
    assert captured["ocr_overrides"] == {
        "mineru_token": "cert-mineru-fake",
        "paddleocr_api_key": "cert-paddle-fake",
        "paddleocr_url": "https://paddle.example/jobs",
        "paddleocr_model": "PaddleOCR-Cert",
    }
    extractors = pipeline.build_cloud_extractors(
        run_cfg,
        overrides=captured["ocr_overrides"],
    )
    assert (
        extractors["mineru"]._headers()["Authorization"]
        == "Bearer cert-mineru-fake"
    )
    paddle = extractors["paddleocr"]
    assert paddle._headers()["Authorization"] == "Bearer cert-paddle-fake"
    assert paddle._jobs_url() == "https://paddle.example/jobs"
    assert paddle._model == "PaddleOCR-Cert"

    captured.clear()
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(pdf),
            "--config",
            str(cfg_path),
            "--prompt",
            "标准",
            "--cert",
            str(cert),
            "--model",
            "cli-model",
            "--api-key",
            "sk-cli-fake-456",
        ],
    )
    assert result.exit_code == 0, result.output
    assert captured["client"]["model"] == "cli-model"
    assert captured["client"]["api_key"] == "sk-cli-fake-456"
    assert "sk-cli-fake-456" not in result.output


def test_cli_cert_bad_or_missing_exit_2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    _clean_env: None,
) -> None:
    """坏 .cert 或文件不存在退出码 2，错误信息不含密钥。"""
    cfg_path = _write_cfg(tmp_path)
    pdf = tmp_path / "dummy.pdf"
    pdf.write_bytes(_multi_page_pdf(1))
    bad = tmp_path / "bad.cert"
    bad.write_bytes(b"not-a-cert")
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(pdf),
            "--config",
            str(cfg_path),
            "--prompt",
            "标准",
            "--cert",
            str(bad),
        ],
    )
    assert result.exit_code == 2
    assert "读取证书失败" in result.output
    missing = tmp_path / "missing.cert"
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(pdf),
            "--config",
            str(cfg_path),
            "--prompt",
            "标准",
            "--cert",
            str(missing),
        ],
    )
    assert result.exit_code == 2
    assert "读取证书失败" in result.output


def test_run_review_cfg_max_tokens_in_first_request_and_recovery(
    tmp_path: Path,
) -> None:
    """配置 max_tokens 进入首次请求体；截断恢复链仍以 16000 重发。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _multi_page_pdf(1))
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        bodies.append(body)
        if len(bodies) == 1:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "截断内容",
                            },
                            "finish_reason": "length",
                        }
                    ],
                    "model": "test-model",
                    "usage": {
                        "prompt_tokens": 5,
                        "completion_tokens": 3,
                    },
                },
            )
        return _chat_response(_result_json(summary="恢复成功"))

    cfg = _cfg(vision_enabled=False)
    cfg.llm.max_tokens = 9000
    summary = run_review(
        [pdf_path],
        cfg=cfg,
        prompt=_PROMPT,
        output_dir=tmp_path / "out",
        cache_root=tmp_path / "cache",
        llm_client=_make_client(handler),
        cloud_extractors={},
        no_cache=True,
    )
    assert summary.outcomes[0].status == "ok"
    assert len(bodies) == 2
    assert bodies[0]["max_tokens"] == 9000
    assert bodies[1]["max_tokens"] == 16000


def test_run_review_default_omits_max_tokens_in_request(
    tmp_path: Path,
) -> None:
    """未配置 max_tokens 时首次请求体不含该字段。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _multi_page_pdf(1))
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(_body(request))
        return _chat_response(_result_json(summary="默认完成"))

    summary = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=False),
        prompt=_PROMPT,
        output_dir=tmp_path / "out2",
        cache_root=tmp_path / "cache2",
        llm_client=_make_client(handler),
        cloud_extractors={},
        no_cache=True,
    )
    assert summary.outcomes[0].status == "ok"
    assert len(bodies) == 1
    assert "max_tokens" not in bodies[0]


def _nested_055_content() -> str:
    """复刻 TASK-055 未设置档请求#1：issues/limitations 嵌在 verdict 内。

    Returns:
        JSON 字符串。
    """
    return json.dumps(
        {
            "verdict": {
                "risk_level": "low",
                "summary": "总体结论",
                "issues": [_issue("嵌套问题")],
                "limitations": ["嵌套局限"],
            }
        },
        ensure_ascii=False,
    )


def _extra_key_055_content() -> str:
    """复刻 TASK-055 未设置档请求#2：顶层多出 issues_note 额外键。

    Returns:
        JSON 字符串。
    """
    return json.dumps(
        {
            "verdict": {"risk_level": "low", "summary": "总体结论"},
            "issues": [_issue("问题一")],
            "limitations": ["无法运行代码复算"],
            "issues_note": None,
        },
        ensure_ascii=False,
    )


def test_single_nested_output_first_pass_zero_retry_pipeline(
    tmp_path: Path,
) -> None:
    """单次审查嵌套输出首过上移：零重发、无抢救事件字段与抢救说明。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _multi_page_pdf(1))
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(_body(request))
        return _chat_response(_nested_055_content())

    emitter, stream = _new_emitter()
    summary = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=False),
        prompt=_PROMPT,
        output_dir=tmp_path / "out",
        cache_root=tmp_path / "cache",
        llm_client=_make_client(handler),
        cloud_extractors={},
        no_cache=True,
        emit=emitter,
    )
    assert summary.ok_count == 1
    assert len(bodies) == 1
    report_dir = summary.outcomes[0].report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert data["verdict"]["summary"] == "总体结论"
    assert [item["title"] for item in data["issues"]] == ["嵌套问题"]
    assert not any("抢救" in item for item in data["limitations"])
    assert "salvaged_batches" not in data["run"]
    markdown = (report_dir / "report.md").read_text(encoding="utf-8")
    assert "- 总结：总体结论" in markdown
    assert "未完整生成" not in markdown
    assert "结构不符合约定 schema" not in markdown
    llm_finished = [
        item for item in _events(stream) if item["event"] == "llm_finished"
    ]
    assert llm_finished[0]["calls"] == 1
    assert "salvage_cause" not in llm_finished[0]


def test_single_structure_salvage_event_and_report_wording(
    tmp_path: Path,
) -> None:
    """顶层额外键仍入重发与抢救链，事件与报告均标结构原因。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _multi_page_pdf(1))
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(_body(request))
        return _chat_response(_extra_key_055_content())

    emitter, stream = _new_emitter()
    summary = run_review(
        [pdf_path],
        cfg=_cfg(vision_enabled=False),
        prompt=_PROMPT,
        output_dir=tmp_path / "out",
        cache_root=tmp_path / "cache",
        llm_client=_make_client(handler),
        cloud_extractors={},
        no_cache=True,
        emit=emitter,
    )
    assert summary.ok_count == 1
    assert len(bodies) == 2
    assert bodies[1]["max_tokens"] == 16000
    report_dir = summary.outcomes[0].report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert [item["title"] for item in data["issues"]] == ["问题一"]
    assert any(
        "模型输出结构不符合约定 schema" in item and "嵌套上移" in item
        for item in data["limitations"]
    )
    assert not any("未完整" in item for item in data["limitations"])
    assert data["run"]["salvaged_batches"] == 1
    markdown = (report_dir / "report.md").read_text(encoding="utf-8")
    assert "模型输出结构不符合约定 schema" in markdown
    assert "未完整生成" not in markdown
    llm_finished = [
        item for item in _events(stream) if item["event"] == "llm_finished"
    ]
    assert llm_finished[0]["salvage_cause"] == "structure"
    assert llm_finished[0]["calls"] == 2


def test_single_length_salvage_event_marks_length(tmp_path: Path) -> None:
    """空正文 finish=length 后重发仍截断：事件与报告均标长度原因。"""
    pdf_path = tmp_path / "paper.pdf"
    _write_pdf(pdf_path, _multi_page_pdf(1))
    truncated = (
        '{"verdict":{"risk_level":"low","summary":"测试"},"issues":['
        + json.dumps(_issue("问题一"), ensure_ascii=False)
        + ',{"category":"数据","severity":"cri'
    )
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _body(request)
        bodies.append(body)
        if body.get("max_tokens") == 12000:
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
                        "prompt_tokens": 5,
                        "completion_tokens": 3,
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": truncated,
                        },
                        "finish_reason": "length",
                    }
                ],
                "model": "test-model",
                "usage": {
                    "prompt_tokens": 5,
                    "completion_tokens": 3,
                },
            },
        )

    cfg = _cfg(vision_enabled=False)
    cfg.llm.max_tokens = 12000
    emitter, stream = _new_emitter()
    summary = run_review(
        [pdf_path],
        cfg=cfg,
        prompt=_PROMPT,
        output_dir=tmp_path / "out",
        cache_root=tmp_path / "cache",
        llm_client=_make_client(handler),
        cloud_extractors={},
        no_cache=True,
        emit=emitter,
    )
    assert summary.ok_count == 1
    assert bodies[0]["max_tokens"] == 12000
    assert bodies[1]["max_tokens"] == 16000
    report_dir = summary.outcomes[0].report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert [item["title"] for item in data["issues"]] == ["问题一"]
    assert any(
        item.startswith("模型输出未完整闭合") for item in data["limitations"]
    )
    assert not any("结构不符合" in item for item in data["limitations"])
    assert data["run"]["salvaged_batches"] == 1
    markdown = (report_dir / "report.md").read_text(encoding="utf-8")
    assert "模型输出未完整闭合" in markdown
    assert "结构不符合约定 schema" not in markdown
    llm_finished = [
        item for item in _events(stream) if item["event"] == "llm_finished"
    ]
    assert llm_finished[0]["salvage_cause"] == "length"
