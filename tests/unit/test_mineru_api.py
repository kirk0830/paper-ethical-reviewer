"""MinerU 云端 API 适配器的离线单元测试（httpx.MockTransport）。"""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import zipfile
from pathlib import Path
from types import ModuleType

import httpx
import pypdfium2 as pdfium
import pytest

from paper_ethical_reviewer.extract.base import ExtractionError
from paper_ethical_reviewer.extract.mineru_api import (
    MINERU_API_BASE,
    MINERU_MODEL_VERSION,
    MinerUApiExtractor,
)

_TOKEN = "test-token"
_BATCH_URL = f"{MINERU_API_BASE}/file-urls/batch"
_RESULT_URL = f"{MINERU_API_BASE}/extract-results/batch"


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

_UPLOAD_URL = "https://upload.example/put-1"
_ZIP_URL = "https://cdn.example/result.zip"


def _make_zip(files: dict[str, str | bytes]) -> bytes:
    """在内存中构造 zip 字节。

    Args:
        files: zip 内路径到内容（字符串按 UTF-8 编码）的映射。

    Returns:
        zip 字节。
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            data = (
                content.encode("utf-8") if isinstance(content, str) else content
            )
            archive.writestr(name, data)
    return buffer.getvalue()


def _result_payload(
    batch_id: str,
    state: str,
    *,
    file_name: str = "paper.pdf",
    zip_url: str | None = None,
    err_msg: str = "",
) -> dict[str, object]:
    """构造批量任务查询响应体。

    Args:
        batch_id: 批量任务 ID。
        state: 任务状态。
        file_name: 文件名。
        zip_url: 结果 zip 地址。
        err_msg: 失败原因。

    Returns:
        响应 JSON 字典。
    """
    entry: dict[str, object] = {
        "file_name": file_name,
        "state": state,
        "err_msg": err_msg,
    }
    if zip_url is not None:
        entry["full_zip_url"] = zip_url
    return {
        "code": 0,
        "msg": "ok",
        "data": {"batch_id": batch_id, "extract_result": [entry]},
    }


def _extractor(
    handler: httpx.MockTransport,
    sleeps: list[float],
    *,
    poll_interval_s: float = 1.0,
    timeout_s: float = 10.0,
    max_pages_per_request: int = 200,
) -> MinerUApiExtractor:
    """构造注入 MockTransport 与记录型 sleep 的抽取器。

    Args:
        handler: MockTransport 处理器。
        sleeps: 记录 sleep 参数与次数的列表。
        poll_interval_s: 轮询间隔。
        timeout_s: 轮询超时。
        max_pages_per_request: 单次请求最大页数。

    Returns:
        抽取器实例。
    """
    return MinerUApiExtractor(
        _TOKEN,
        transport=handler,
        poll_interval_s=poll_interval_s,
        timeout_s=timeout_s,
        sleep=sleeps.append,
        max_pages_per_request=max_pages_per_request,
    )


def _success_handler(
    requests: list[httpx.Request],
    zip_bytes: bytes,
    states: tuple[str, ...],
) -> httpx.MockTransport:
    """构造上传→轮询→下载的模拟处理器。

    Args:
        requests: 记录全部请求的列表。
        zip_bytes: 结果 zip 字节。
        states: 轮询状态序列。

    Returns:
        MockTransport 实例。
    """
    remaining = list(states)

    def handle(request: httpx.Request) -> httpx.Response:
        """处理单个模拟请求。"""
        requests.append(request)
        url = str(request.url)
        if request.method == "POST" and url == _BATCH_URL:
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "msg": "ok",
                    "data": {
                        "batch_id": "batch-1",
                        "file_urls": [_UPLOAD_URL],
                    },
                },
            )
        if request.method == "PUT" and url == _UPLOAD_URL:
            return httpx.Response(200)
        if request.method == "GET" and url == f"{_RESULT_URL}/batch-1":
            state = remaining.pop(0) if len(remaining) > 1 else remaining[0]
            if state == "done":
                return httpx.Response(
                    200,
                    json=_result_payload(
                        "batch-1",
                        "done",
                        zip_url=_ZIP_URL,
                    ),
                )
            return httpx.Response(
                200,
                json=_result_payload("batch-1", state),
            )
        if request.method == "GET" and url == _ZIP_URL:
            return httpx.Response(200, content=zip_bytes)
        return httpx.Response(404, text=f"unexpected: {request.method} {url}")

    return httpx.MockTransport(handle)


def test_full_md_success_flow(tmp_path: Path) -> None:
    """完整流程：申请链接→上传→轮询 running→done→下载 full.md。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_bytes = _factory.single_column_pdf()
    pdf_path.write_bytes(pdf_bytes)
    zip_bytes = _make_zip({"full.md": "# Result\n\nHello MinerU."})
    requests: list[httpx.Request] = []
    sleeps: list[float] = []
    transport = _success_handler(requests, zip_bytes, ("running", "done"))
    extractor = _extractor(transport, sleeps)

    result = extractor.extract(pdf_path)

    assert result.backend == "mineru-api"
    assert result.backend_version == "1"
    assert result.pages == 1
    assert result.quality_ok is True
    assert result.markdown == "# Result\n\nHello MinerU."
    assert result.warnings == ("page anchors unavailable",)
    assert sleeps == [1.0]

    post = requests[0]
    assert post.headers["Authorization"] == f"Bearer {_TOKEN}"
    body = json.loads(post.content)
    assert body["model_version"] == MINERU_MODEL_VERSION
    assert body["files"][0]["name"] == "paper.pdf"
    assert body["files"][0]["is_ocr"] is True
    assert body["files"][0]["data_id"]
    put = next(r for r in requests if r.method == "PUT")
    assert put.content == pdf_bytes
    poll = next(
        r for r in requests if r.method == "GET" and _RESULT_URL in str(r.url)
    )
    assert poll.headers["Authorization"] == f"Bearer {_TOKEN}"


def test_content_list_rebuilds_page_anchors(tmp_path: Path) -> None:
    """Zip 含 content_list.json 时按页重建页码锚点。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.multi_page_pdf())
    content_list = [
        {
            "type": "title",
            "text": "Paper Title",
            "text_level": 1,
            "page_idx": 0,
        },
        {"type": "text", "text": "Page one body.", "page_idx": 0},
        {"type": "text", "text": "Page two body.", "page_idx": 1},
    ]
    zip_bytes = _make_zip(
        {
            "nested/full.md": "# Fallback",
            "nested/paper_content_list.json": json.dumps(content_list),
        }
    )
    sleeps: list[float] = []
    transport = _success_handler([], zip_bytes, ("done",))
    extractor = _extractor(transport, sleeps)

    result = extractor.extract(pdf_path)

    assert result.pages == 2
    assert result.warnings == ()
    assert result.markdown == (
        "<!-- page: 1 -->\n# Paper Title\n\nPage one body.\n\n"
        "<!-- page: 2 -->\nPage two body."
    )
    assert "Fallback" not in result.markdown
    assert sleeps == []


@pytest.mark.parametrize(
    "content_entry",
    [
        json.dumps([{"type": "text", "text": "no page idx"}]),
        json.dumps([{"type": "text", "text": "x", "page_idx": 0}, "bad"]),
        json.dumps([{"type": "mystery", "text": "x", "page_idx": 0}]),
        "{not-json",
        json.dumps({"type": "text"}),
    ],
)
def test_invalid_content_list_falls_back_to_full_md(
    tmp_path: Path,
    content_entry: str,
) -> None:
    """缺失或异常 content_list 时回退 full.md 并给出告警。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.single_column_pdf())
    zip_bytes = _make_zip(
        {
            "full.md": "# Fallback\n\nBody text.",
            "content_list.json": content_entry,
        }
    )
    sleeps: list[float] = []
    transport = _success_handler([], zip_bytes, ("done",))
    extractor = _extractor(transport, sleeps)

    result = extractor.extract(pdf_path)

    assert result.markdown == "# Fallback\n\nBody text."
    assert result.warnings == ("page anchors unavailable",)


def test_zip_missing_full_md_raises(tmp_path: Path) -> None:
    """Zip 内缺少 full.md 时抛 ExtractionError。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.single_column_pdf())
    zip_bytes = _make_zip({"other.md": "nothing"})
    sleeps: list[float] = []
    transport = _success_handler([], zip_bytes, ("done",))
    extractor = _extractor(transport, sleeps)

    with pytest.raises(ExtractionError, match="full.md"):
        extractor.extract(pdf_path)


def test_failed_state_raises_with_err_msg(tmp_path: Path) -> None:
    """任务失败状态立即抛错并包含 err_msg。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.single_column_pdf())
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        """处理单个模拟请求。"""
        requests.append(request)
        url = str(request.url)
        if request.method == "POST" and url == _BATCH_URL:
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "batch_id": "batch-1",
                        "file_urls": [_UPLOAD_URL],
                    },
                },
            )
        if request.method == "PUT":
            return httpx.Response(200)
        return httpx.Response(
            200,
            json=_result_payload(
                "batch-1",
                "failed",
                err_msg="文件格式不支持",
            ),
        )

    sleeps: list[float] = []
    extractor = _extractor(httpx.MockTransport(handle), sleeps)

    with pytest.raises(ExtractionError, match="文件格式不支持"):
        extractor.extract(pdf_path)
    assert sleeps == []


def test_poll_timeout_raises_without_real_wait(tmp_path: Path) -> None:
    """轮询超时抛错，注入的 sleep 被调用但不真实等待。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.single_column_pdf())
    sleeps: list[float] = []

    def handle(request: httpx.Request) -> httpx.Response:
        """处理单个模拟请求。"""
        url = str(request.url)
        if request.method == "POST" and url == _BATCH_URL:
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "batch_id": "batch-1",
                        "file_urls": [_UPLOAD_URL],
                    },
                },
            )
        if request.method == "PUT":
            return httpx.Response(200)
        return httpx.Response(200, json=_result_payload("batch-1", "running"))

    extractor = _extractor(
        httpx.MockTransport(handle),
        sleeps,
        poll_interval_s=0.2,
        timeout_s=0.5,
    )

    with pytest.raises(ExtractionError, match="超时"):
        extractor.extract(pdf_path)
    assert sleeps == [0.2, 0.2]


def test_zero_timeout_raises_immediately(tmp_path: Path) -> None:
    """timeout_s=0 时首轮即判超时且不调用 sleep。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.single_column_pdf())
    sleeps: list[float] = []

    def handle(request: httpx.Request) -> httpx.Response:
        """处理单个模拟请求。"""
        if request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "batch_id": "batch-1",
                        "file_urls": [_UPLOAD_URL],
                    },
                },
            )
        if request.method == "PUT":
            return httpx.Response(200)
        return httpx.Response(200, json=_result_payload("batch-1", "pending"))

    extractor = _extractor(
        httpx.MockTransport(handle),
        sleeps,
        poll_interval_s=1.0,
        timeout_s=0.0,
    )

    with pytest.raises(ExtractionError, match="超时"):
        extractor.extract(pdf_path)
    assert sleeps == []


def test_http_error_raises(tmp_path: Path) -> None:
    """申请上传链接返回非 2xx 时抛 ExtractionError。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.single_column_pdf())

    def handle(request: httpx.Request) -> httpx.Response:
        """处理单个模拟请求。"""
        return httpx.Response(500, text="server broke")

    extractor = _extractor(httpx.MockTransport(handle), [])

    with pytest.raises(ExtractionError, match="HTTP 500"):
        extractor.extract(pdf_path)


def test_business_code_nonzero_raises(tmp_path: Path) -> None:
    """业务码非 0 时抛 ExtractionError 并包含 msg。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.single_column_pdf())

    def handle(request: httpx.Request) -> httpx.Response:
        """处理单个模拟请求。"""
        return httpx.Response(
            200,
            json={"code": -60005, "msg": "文件大小超出限制"},
        )

    extractor = _extractor(httpx.MockTransport(handle), [])

    with pytest.raises(ExtractionError, match="文件大小超出限制"):
        extractor.extract(pdf_path)


def test_upload_failure_raises(tmp_path: Path) -> None:
    """预签名 URL 上传失败时抛 ExtractionError。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_factory.single_column_pdf())

    def handle(request: httpx.Request) -> httpx.Response:
        """处理单个模拟请求。"""
        if request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "batch_id": "batch-1",
                        "file_urls": [_UPLOAD_URL],
                    },
                },
            )
        return httpx.Response(403, text="denied")

    extractor = _extractor(httpx.MockTransport(handle), [])

    with pytest.raises(ExtractionError, match="上传失败"):
        extractor.extract(pdf_path)


@pytest.mark.parametrize("token", ["", "   "])
def test_empty_token_raises_value_error(token: str) -> None:
    """Token 为空时构造即抛 ValueError。"""
    with pytest.raises(ValueError, match="token"):
        MinerUApiExtractor(token)


def test_split_large_pdf_and_merge_page_anchors(tmp_path: Path) -> None:
    """5 页 PDF 按每份 2 页拆成 3 次提交，合并后页锚点连续。"""
    pdf_path = tmp_path / "paper.pdf"
    pages = [
        _factory.PageSpec(
            ops=(_factory.TextOp(72, 720, f"Page {index} source line."),)
        )
        for index in range(1, 6)
    ]
    pdf_path.write_bytes(_factory.build_pdf(pages))
    submissions: list[dict[str, object]] = []
    uploads: list[bytes] = []
    part_lengths = [2, 2, 1]
    part_names: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        """处理按批次编号区分的模拟请求。"""
        url = str(request.url)
        if request.method == "POST" and url == _BATCH_URL:
            body = json.loads(request.content)
            number = len(submissions) + 1
            file_name = body["files"][0]["name"]
            part_names.append(file_name)
            submissions.append(body)
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "batch_id": f"batch-{number}",
                        "file_urls": [f"https://upload.example/{number}"],
                    },
                },
            )
        if request.method == "PUT":
            uploads.append(request.content)
            return httpx.Response(200)
        if "/extract-results/batch/" in url:
            number = int(url.rsplit("-", 1)[-1])
            return httpx.Response(
                200,
                json=_result_payload(
                    f"batch-{number}",
                    "done",
                    file_name=part_names[number - 1],
                    zip_url=f"https://cdn.example/{number}.zip",
                ),
            )
        if url.startswith("https://cdn.example/"):
            number = int(
                url.rsplit("/", 1)[-1].split(".")[0],
            )
            pages_in_part = part_lengths[number - 1]
            items = [
                {
                    "type": "text",
                    "text": f"part{number} page {index + 1}",
                    "page_idx": index,
                }
                for index in range(pages_in_part)
            ]
            return httpx.Response(
                200,
                content=_make_zip(
                    {
                        "full.md": f"# part {number}",
                        "content_list.json": json.dumps(items),
                    }
                ),
            )
        return httpx.Response(404, text="unexpected")

    sleeps: list[float] = []
    extractor = _extractor(
        httpx.MockTransport(handle),
        sleeps,
        max_pages_per_request=2,
    )

    result = extractor.extract(pdf_path)

    assert result.pages == 5
    assert len(submissions) == 3
    assert result.warnings[0] == "split_pdf: 5 pages into 3 parts"
    assert "page anchors unavailable" not in result.warnings
    anchors = [f"<!-- page: {number} -->" for number in range(1, 6)]
    positions = [result.markdown.index(anchor) for anchor in anchors]
    assert positions == sorted(positions)
    texts = [
        "part1 page 1",
        "part1 page 2",
        "part2 page 1",
        "part2 page 2",
        "part3 page 1",
    ]
    text_positions = [result.markdown.index(text) for text in texts]
    assert text_positions == sorted(text_positions)
    page_counts = []
    for index, uploaded in enumerate(uploads, start=1):
        part_file = tmp_path / f"upload-{index}.pdf"
        part_file.write_bytes(uploaded)
        document = pdfium.PdfDocument(str(part_file))
        try:
            page_counts.append(len(document))
        finally:
            document.close()
    assert page_counts == [2, 2, 1]


def test_split_keeps_full_md_warning(tmp_path: Path) -> None:
    """分片 zip 缺少 content_list 时保留回退告警并拼接 full.md。"""
    pdf_path = tmp_path / "paper.pdf"
    pages = [
        _factory.PageSpec(
            ops=(_factory.TextOp(72, 720, f"Split page {index}."),)
        )
        for index in range(1, 4)
    ]
    pdf_path.write_bytes(_factory.build_pdf(pages))
    counter = {"n": 0}

    def handle(request: httpx.Request) -> httpx.Response:
        """处理按批次编号区分的模拟请求。"""
        url = str(request.url)
        if request.method == "POST" and url == _BATCH_URL:
            counter["n"] += 1
            number = counter["n"]
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "batch_id": f"batch-{number}",
                        "file_urls": [f"https://upload.example/{number}"],
                    },
                },
            )
        if request.method == "PUT":
            return httpx.Response(200)
        if "/extract-results/batch/" in url:
            number = url.rsplit("-", 1)[-1]
            return httpx.Response(
                200,
                json=_result_payload(
                    f"batch-{number}",
                    "done",
                    file_name=f"part-{number}.pdf",
                    zip_url=f"https://cdn.example/{number}.zip",
                ),
            )
        if url.startswith("https://cdn.example/"):
            number = url.rsplit("/", 1)[-1].split(".")[0]
            return httpx.Response(
                200,
                content=_make_zip({"full.md": f"part {number} text"}),
            )
        return httpx.Response(404, text="unexpected")

    extractor = _extractor(
        httpx.MockTransport(handle),
        [],
        max_pages_per_request=1,
    )

    result = extractor.extract(pdf_path)

    assert result.pages == 3
    assert result.warnings[0] == "split_pdf: 3 pages into 3 parts"
    assert "page anchors unavailable" in result.warnings
    assert result.markdown == ("part 1 text\n\npart 2 text\n\npart 3 text")
