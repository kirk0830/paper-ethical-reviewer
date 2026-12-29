"""PaddleOCR 云端 API 适配器的离线单元测试（httpx.MockTransport）。"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import httpx
import pytest

from paper_ethical_reviewer.extract.base import ExtractionError
from paper_ethical_reviewer.extract.paddleocr_api import (
    PADDLEOCR_DEFAULT_JOB_URL,
    PADDLEOCR_DEFAULT_MODEL,
    PaddleOcrApiExtractor,
)

_KEY = "test-key"
_JOBS_URL = PADDLEOCR_DEFAULT_JOB_URL
_JSONL_URL = "https://cdn.example/result.jsonl"
_MD_URL = "https://cdn.example/result.md"


@pytest.fixture(autouse=True)
def _clear_paddle_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """清除 PaddleOCR 相关环境变量，避免测试受本机环境影响。"""
    for name in (
        "PADDLE_OCR_API",
        "PADDLE_OCR_URL",
        "PADDLE_OCR_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)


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


def _jsonl(*page_texts: str) -> str:
    """构造逐页 JSONL 结果文本。

    Args:
        *page_texts: 每页 Markdown 文本。

    Returns:
        JSONL 字符串（每行一页）。
    """
    lines = [
        json.dumps(
            {
                "result": {
                    "layoutParsingResults": [
                        {"markdown": {"text": text}},
                    ]
                }
            },
            ensure_ascii=False,
        )
        for text in page_texts
    ]
    return "\n".join(lines) + "\n"


def _extractor(
    handler: httpx.MockTransport,
    sleeps: list[float],
    *,
    poll_interval_s: float = 1.0,
    timeout_s: float = 10.0,
) -> PaddleOcrApiExtractor:
    """构造注入 MockTransport 与记录型 sleep 的抽取器。

    Args:
        handler: MockTransport 处理器。
        sleeps: 记录 sleep 参数的列表。
        poll_interval_s: 轮询间隔。
        timeout_s: 轮询超时。

    Returns:
        抽取器实例。
    """
    return PaddleOcrApiExtractor(
        _KEY,
        transport=handler,
        poll_interval_s=poll_interval_s,
        timeout_s=timeout_s,
        sleep=sleeps.append,
    )


def _success_handler(
    requests: list[httpx.Request],
    states: tuple[str, ...],
    *,
    result_url: dict[str, str],
    jsonl_text: str = "",
    markdown_text: str = "",
    job_url: str = _JOBS_URL,
) -> httpx.MockTransport:
    """构造提交→轮询→下载的模拟处理器。

    Args:
        requests: 记录全部请求的列表。
        states: 轮询状态序列。
        result_url: done 响应中的 ``data.resultUrl`` 字典。
        jsonl_text: jsonUrl 下载内容。
        markdown_text: markdownUrl 下载内容。
        job_url: 期望的 job 地址。

    Returns:
        MockTransport 实例。
    """
    remaining = list(states)

    def handle(request: httpx.Request) -> httpx.Response:
        """处理单个模拟请求。"""
        requests.append(request)
        url = str(request.url)
        if request.method == "POST" and url == job_url:
            return httpx.Response(
                200,
                json={"code": 0, "msg": "Success", "data": {"jobId": "job-1"}},
            )
        if request.method == "GET" and url == f"{job_url}/job-1":
            state = remaining.pop(0) if len(remaining) > 1 else remaining[0]
            data: dict[str, object] = {"jobId": "job-1", "state": state}
            if state == "done":
                data["resultUrl"] = result_url
            return httpx.Response(
                200,
                json={"code": 0, "msg": "Success", "data": data},
            )
        if request.method == "GET" and url == _JSONL_URL:
            return httpx.Response(200, text=jsonl_text)
        if request.method == "GET" and url == _MD_URL:
            return httpx.Response(200, text=markdown_text)
        return httpx.Response(404, text=f"unexpected: {request.method} {url}")

    return httpx.MockTransport(handle)


def test_success_builds_page_anchors(tmp_path: Path) -> None:
    """完整成功流程：提交→轮询 running→done→下载 JSONL 重建页锚点。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_bytes = _factory.multi_page_pdf()
    pdf_path.write_bytes(pdf_bytes)
    requests: list[httpx.Request] = []
    sleeps: list[float] = []
    transport = _success_handler(
        requests,
        ("running", "done"),
        result_url={"jsonUrl": _JSONL_URL, "markdownUrl": _MD_URL},
        jsonl_text=_jsonl("Page one text.", "Page two text."),
    )
    extractor = _extractor(transport, sleeps)

    result = extractor.extract(pdf_path)

    assert result.backend == "paddleocr-api"
    assert result.backend_version == "1"
    assert result.pages == 2
    assert result.quality_ok is True
    assert result.warnings == ()
    assert result.markdown == (
        "<!-- page: 1 -->\nPage one text.\n\n<!-- page: 2 -->\nPage two text."
    )
    assert sleeps == [1.0]

    post = requests[0]
    assert post.headers["Authorization"] == f"Bearer {_KEY}"
    assert PADDLEOCR_DEFAULT_MODEL == "PaddleOCR-VL-1.8"
    assert PADDLEOCR_DEFAULT_MODEL in post.content.decode("utf-8", "ignore")
    body = post.content
    assert b'name="file"' in body
    assert b'name="model"' in body
    assert b'name="optionalPayload"' in body
    assert pdf_bytes in body
    poll = next(
        r for r in requests if r.method == "GET" and "/jobs/job-1" in str(r.url)
    )
    assert poll.headers["Authorization"] == f"Bearer {_KEY}"


def test_missing_json_url_falls_back_to_markdown(tmp_path: Path) -> None:
    """缺少 jsonUrl 时回退 markdownUrl 并给出告警。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.single_column_pdf())
    sleeps: list[float] = []
    transport = _success_handler(
        [],
        ("done",),
        result_url={"markdownUrl": _MD_URL},
        markdown_text="# Fallback Markdown",
    )
    extractor = _extractor(transport, sleeps)

    result = extractor.extract(pdf_path)

    assert result.markdown == "# Fallback Markdown"
    assert result.warnings == ("page anchors unavailable",)
    assert result.pages == 1


def test_invalid_jsonl_falls_back_to_markdown(tmp_path: Path) -> None:
    """JSONL 结构无法识别时回退 markdownUrl 并给出告警。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.single_column_pdf())
    sleeps: list[float] = []
    transport = _success_handler(
        [],
        ("done",),
        result_url={"jsonUrl": _JSONL_URL, "markdownUrl": _MD_URL},
        jsonl_text="not json at all\n",
        markdown_text="# Fallback Markdown",
    )
    extractor = _extractor(transport, sleeps)

    result = extractor.extract(pdf_path)

    assert result.markdown == "# Fallback Markdown"
    assert result.warnings == ("page anchors unavailable",)


def test_unparseable_result_without_markdown_raises(tmp_path: Path) -> None:
    """JSONL 无法解析且缺少 markdownUrl 时抛错。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.single_column_pdf())
    sleeps: list[float] = []
    transport = _success_handler(
        [],
        ("done",),
        result_url={"jsonUrl": _JSONL_URL},
        jsonl_text="not json at all\n",
    )
    extractor = _extractor(transport, sleeps)

    with pytest.raises(ExtractionError, match="markdownUrl"):
        extractor.extract(pdf_path)


def test_failed_state_raises_with_error_msg(tmp_path: Path) -> None:
    """任务 failed 状态立即抛错并包含 errorMsg。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.single_column_pdf())

    def handle(request: httpx.Request) -> httpx.Response:
        """处理单个模拟请求。"""
        url = str(request.url)
        if request.method == "POST" and url == _JOBS_URL:
            return httpx.Response(
                200,
                json={"code": 0, "data": {"jobId": "job-1"}},
            )
        if "/jobs/job-1" in url:
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "jobId": "job-1",
                        "state": "failed",
                        "errorMsg": "文件内容无法解析",
                    },
                },
            )
        return httpx.Response(404, text="unexpected")

    sleeps: list[float] = []
    extractor = _extractor(httpx.MockTransport(handle), sleeps)

    with pytest.raises(ExtractionError, match="文件内容无法解析"):
        extractor.extract(pdf_path)
    assert sleeps == []


def test_poll_timeout_uses_injected_sleep(tmp_path: Path) -> None:
    """轮询超时抛错，注入的 sleep 被调用但不真实等待。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.single_column_pdf())
    sleeps: list[float] = []
    transport = _success_handler(
        [],
        ("pending",),
        result_url={},
    )
    extractor = _extractor(
        transport,
        sleeps,
        poll_interval_s=0.5,
        timeout_s=1.0,
    )

    with pytest.raises(ExtractionError, match="超时"):
        extractor.extract(pdf_path)
    assert sleeps == [0.5, 0.5]


def test_http_error_raises(tmp_path: Path) -> None:
    """HTTP 非 2xx 时抛 ExtractionError。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.single_column_pdf())

    def handle(request: httpx.Request) -> httpx.Response:
        """处理单个模拟请求。"""
        return httpx.Response(403, text="invalid token")

    extractor = _extractor(httpx.MockTransport(handle), [])

    with pytest.raises(ExtractionError, match="HTTP 403"):
        extractor.extract(pdf_path)


def test_business_code_nonzero_raises(tmp_path: Path) -> None:
    """业务码非 0 时抛 ExtractionError 并包含 msg。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.single_column_pdf())

    def handle(request: httpx.Request) -> httpx.Response:
        """处理单个模拟请求。"""
        return httpx.Response(
            200,
            json={"code": 12001, "msg": "已达每日页数上限"},
        )

    extractor = _extractor(httpx.MockTransport(handle), [])

    with pytest.raises(ExtractionError, match="已达每日页数上限"):
        extractor.extract(pdf_path)


@pytest.mark.parametrize("key", ["", "  "])
def test_empty_key_raises_value_error(key: str) -> None:
    """api_key 为空时构造即抛 ValueError。"""
    with pytest.raises(ValueError, match="api_key"):
        PaddleOcrApiExtractor(key)


def _post_body(request: httpx.Request) -> str:
    """返回 POST 请求体的 UTF-8 文本表示。"""
    return request.content.decode("utf-8", "ignore")


def test_env_overrides_job_url_and_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """环境变量 PADDLE_OCR_URL / PADDLE_OCR_MODEL 覆盖默认地址与模型。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.single_column_pdf())
    env_url = "https://custom.example/api/jobs"
    env_model = "Custom-Model-1.0"
    monkeypatch.setenv("PADDLE_OCR_URL", env_url)
    monkeypatch.setenv("PADDLE_OCR_MODEL", env_model)
    requests: list[httpx.Request] = []
    sleeps: list[float] = []
    transport = _success_handler(
        requests,
        ("done",),
        result_url={"jsonUrl": _JSONL_URL},
        jsonl_text=_jsonl("Page one text."),
        job_url=env_url,
    )
    extractor = PaddleOcrApiExtractor(
        _KEY,
        transport=transport,
        poll_interval_s=1.0,
        timeout_s=10.0,
        sleep=sleeps.append,
    )

    result = extractor.extract(pdf_path)

    assert result.pages == 1
    posts = [r for r in requests if r.method == "POST"]
    assert [str(r.url) for r in posts] == [env_url]
    assert env_model in _post_body(posts[0])
    polls = [
        r
        for r in requests
        if r.method == "GET" and str(r.url).startswith(env_url)
    ]
    assert [str(r.url) for r in polls] == [f"{env_url}/job-1"]


def test_explicit_args_override_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """显式 job_url / model 参数优先于环境变量。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.single_column_pdf())
    monkeypatch.setenv("PADDLE_OCR_URL", "https://env.example/jobs")
    monkeypatch.setenv("PADDLE_OCR_MODEL", "Env-Model")
    explicit_url = "https://explicit.example/jobs"
    explicit_model = "Explicit-Model"
    requests: list[httpx.Request] = []
    sleeps: list[float] = []
    transport = _success_handler(
        requests,
        ("done",),
        result_url={"jsonUrl": _JSONL_URL},
        jsonl_text=_jsonl("Page two text."),
        job_url=explicit_url,
    )
    extractor = PaddleOcrApiExtractor(
        _KEY,
        job_url=explicit_url,
        model=explicit_model,
        transport=transport,
        poll_interval_s=1.0,
        timeout_s=10.0,
        sleep=sleeps.append,
    )

    extractor.extract(pdf_path)

    posts = [r for r in requests if r.method == "POST"]
    assert [str(r.url) for r in posts] == [explicit_url]
    body = _post_body(posts[0])
    assert explicit_model in body
    assert "Env-Model" not in body
    polls = [
        r for r in requests if r.method == "GET" and "/job-1" in str(r.url)
    ]
    assert [str(r.url) for r in polls] == [f"{explicit_url}/job-1"]


def test_blank_explicit_args_fall_back_to_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """显式参数为空白时按环境变量解析。"""
    monkeypatch.setenv("PADDLE_OCR_URL", "https://env.example/jobs")
    monkeypatch.setenv("PADDLE_OCR_MODEL", "Env-Model")
    extractor = PaddleOcrApiExtractor(_KEY, job_url="  ", model="\t")
    assert extractor._jobs_url() == "https://env.example/jobs"
    assert extractor._model == "Env-Model"


def test_defaults_without_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """无环境变量与显式参数时使用默认地址与模型。"""
    del monkeypatch
    extractor = PaddleOcrApiExtractor(_KEY)
    assert extractor._jobs_url() == (
        "https://paddleocr.aistudio-app.com/api/v2/ocr/jobs"
    )
    assert extractor._model == "PaddleOCR-VL-1.8"
