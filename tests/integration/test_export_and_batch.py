"""导出参数、batch 夹具与回退事件集成测试（假 LLM，无真实网络）。"""

from __future__ import annotations

import importlib.util
import io
import json
import re
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

from paper_ethical_reviewer.config import AppConfig
from paper_ethical_reviewer.discover import discover_papers
from paper_ethical_reviewer.events import EventEmitter
from paper_ethical_reviewer.llm import LlmClient
from paper_ethical_reviewer.llm.review import MERGE_SYSTEM_PROMPT
from paper_ethical_reviewer.pipeline import run_review

pytestmark = pytest.mark.integration

_PROMPT = "审查标准文本"
_FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "batch"
_EXPORT_PATTERN = re.compile(r"\d{8}-\d{6}")
_REVIEW_CONTENT = json.dumps(
    {
        "verdict": {"risk_level": "low", "summary": "总体风险较低"},
        "issues": [],
        "limitations": ["无法运行代码复算"],
    },
    ensure_ascii=False,
)
_PARTIAL_CONTENT = json.dumps(
    {
        "verdict": {"risk_level": "low", "summary": "部分"},
        "issues": [],
        "limitations": [],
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


def _cfg(*, context_window: int = 128000) -> AppConfig:
    """构造使用本地抽取与假 LLM 的测试配置。

    Args:
        context_window: 上下文窗口 token 数。

    Returns:
        应用配置实例。
    """
    return AppConfig(
        llm={
            "base_url": "https://api.example.com/v1",
            "model": "test-model",
            "reasoning_effort": "high",
            "context_window": context_window,
        },
        ocr={"mode": "local"},
        vision={"enabled": False},
    )


def _chat_response(content: str = _REVIEW_CONTENT) -> httpx.Response:
    """构造成功的 chat completions 响应。

    Args:
        content: choices[0].message.content。

    Returns:
        HTTP 200 响应。
    """
    return httpx.Response(
        200,
        json={
            "choices": [
                {
                    "message": {"role": "assistant", "content": content},
                }
            ],
            "model": "test-model",
            "usage": {"prompt_tokens": 11, "completion_tokens": 7},
        },
    )


def _make_client(
    handler: Callable[[httpx.Request], httpx.Response] | None = None,
) -> LlmClient:
    """构造带 MockTransport 的假 LLM 客户端。

    Args:
        handler: 请求处理函数；None 时恒返回合法审查 JSON。

    Returns:
        LlmClient 实例。
    """
    transport = httpx.MockTransport(
        handler if handler is not None else lambda _request: _chat_response()
    )
    return LlmClient(
        "https://api.example.com/v1",
        "sk-test-secret",
        "test-model",
        transport=transport,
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


def _copy_batch(tmp_path: Path) -> Path:
    """把 batch 夹具复制到 tmp_path，避免测试写入仓库夹具目录。

    Args:
        tmp_path: pytest 临时目录。

    Returns:
        复制后的批处理根目录。
    """
    target = tmp_path / "batch"
    shutil.copytree(_FIXTURE_DIR, target)
    return target


def _export_files(folder: Path, pattern: str = r".*\.md$") -> list[Path]:
    """列出目录中匹配导出命名的文件。

    Args:
        folder: 待检查目录。
        pattern: 文件名正则。

    Returns:
        排序后的匹配文件列表。
    """
    regex = re.compile(pattern)
    return sorted(
        item for item in folder.iterdir() if regex.fullmatch(item.name)
    )


def test_batch_fixture_discover_grouping(tmp_path: Path) -> None:
    """批处理夹具按三种输入模式分组正确：3 篇、正文/SI 角色与 id 各异。"""
    batch = _copy_batch(tmp_path)
    papers = discover_papers([batch])
    assert [paper.source_name for paper in papers] == [
        "paper-1",
        "paper-2",
        "paper-3",
    ]
    assert all(len(paper.documents) == 2 for paper in papers)
    assert [[doc.role for doc in paper.documents] for paper in papers] == [
        ["main", "si"],
        ["main", "si"],
        ["main", "si"],
    ]
    assert [paper.documents[1].path.name for paper in papers] == [
        "supporting_information.pdf"
    ] * 3
    assert len({paper.paper_id for paper in papers}) == 3
    assert len({paper.documents[0].sha256 for paper in papers}) == 3

    folder_paper = discover_papers([batch / "paper-2"])[0]
    assert folder_paper.source_name == "paper-2"
    assert [doc.role for doc in folder_paper.documents] == ["main", "si"]

    single_paper = discover_papers([batch / "paper-1" / "main.pdf"])[0]
    assert single_paper.source_name == "main"
    assert [doc.role for doc in single_paper.documents] == ["main"]


def test_batch_export_in_place_writes_each_source_folder(
    tmp_path: Path,
) -> None:
    """批量 --export-in-place：每篇落盘到各自源文件夹并发出导出事件。"""
    batch = _copy_batch(tmp_path)
    emitter, stream = _new_emitter()
    summary = run_review(
        [batch],
        cfg=_cfg(),
        prompt=_PROMPT,
        output_dir=tmp_path / "reports",
        cache_root=tmp_path / "cache",
        llm_client=_make_client(),
        cloud_extractors={},
        export_in_place=True,
        emit=emitter,
    )
    assert summary.ok_count == 3
    assert summary.failed_count == 0
    events = _events(stream)
    exported_events = [
        event for event in events if event["event"] == "report_exported"
    ]
    assert len(exported_events) == 3
    assert not any(event["event"] == "export_fallback" for event in events)
    started_events = {
        event["source_name"]: event
        for event in events
        if event["event"] == "paper_started"
    }
    for name in ("paper-1", "paper-2", "paper-3"):
        folder = batch / name
        started = started_events[name]
        assert started["source_dir"] == str(folder.resolve())
        found = _export_files(
            folder,
            r"paper-ethical-review-\d{4}\d{2}\d{2}-\d{6}\.md",
        )
        assert len(found) == 1
        assert _EXPORT_PATTERN.search(found[0].name)
        paper_id = started["paper_id"]
        report_dir = tmp_path / "reports" / paper_id
        assert found[0].read_text(encoding="utf-8") == (
            report_dir / "report.md"
        ).read_text(encoding="utf-8")
        assert not (folder / "report.json").exists()
        names = [event["event"] for event in events]
        written_idx = next(
            index
            for index, event in enumerate(events)
            if event["event"] == "report_written"
            and event["paper_id"] == paper_id
        )
        exported_idx = next(
            index
            for index, event in enumerate(events)
            if event["event"] == "report_exported"
            and event["paper_id"] == paper_id
        )
        finished_idx = next(
            index
            for index, event in enumerate(events)
            if event["event"] == "paper_finished"
            and event["paper_id"] == paper_id
        )
        assert written_idx < exported_idx < finished_idx
        assert len(names) > finished_idx


def test_single_folder_export_in_place_writes_folder(
    tmp_path: Path,
) -> None:
    """单个平铺文件夹 --export-in-place：导出到该文件夹内。"""
    batch = _copy_batch(tmp_path)
    folder = batch / "paper-1"
    emitter, stream = _new_emitter()
    summary = run_review(
        [folder],
        cfg=_cfg(),
        prompt=_PROMPT,
        output_dir=tmp_path / "reports",
        cache_root=tmp_path / "cache",
        llm_client=_make_client(),
        cloud_extractors={},
        export_in_place=True,
        emit=emitter,
    )
    assert summary.ok_count == 1
    outcome = summary.outcomes[0]
    assert outcome.report_dir is not None
    found = _export_files(
        folder,
        r"paper-ethical-review-\d{8}-\d{6}\.md",
    )
    assert len(found) == 1
    assert found[0].read_text(encoding="utf-8") == (
        outcome.report_dir / "report.md"
    ).read_text(encoding="utf-8")
    events = _events(stream)
    exported = [
        event for event in events if event["event"] == "report_exported"
    ]
    assert len(exported) == 1
    assert exported[0]["paper_id"] == outcome.paper_id
    assert exported[0]["path"] == str(found[0].resolve())
    started = next(
        event for event in events if event["event"] == "paper_started"
    )
    assert started["source_name"] == "paper-1"
    assert started["source_dir"] == str(folder.resolve())


def test_single_file_export_dir_writes_sanitized_name(
    tmp_path: Path,
) -> None:
    """单个 PDF 文件 --export-dir：导出到指定目录并用安全化 stem 命名。"""
    pdf = _copy_batch(tmp_path) / "paper-1" / "main.pdf"
    renamed = tmp_path / "My Paper.pdf"
    shutil.copyfile(pdf, renamed)
    export_dir = tmp_path / "exports"
    emitter, stream = _new_emitter()
    summary = run_review(
        [renamed],
        cfg=_cfg(),
        prompt=_PROMPT,
        output_dir=tmp_path / "reports",
        cache_root=tmp_path / "cache",
        llm_client=_make_client(),
        cloud_extractors={},
        export_dir=export_dir,
        emit=emitter,
    )
    assert summary.ok_count == 1
    outcome = summary.outcomes[0]
    assert outcome.report_dir is not None
    found = _export_files(
        export_dir,
        r"My_Paper-ethical-review-\d{8}-\d{6}\.md",
    )
    assert len(found) == 1
    assert found[0].read_text(encoding="utf-8") == (
        outcome.report_dir / "report.md"
    ).read_text(encoding="utf-8")
    assert [item.name for item in export_dir.iterdir()] == [found[0].name]
    events = _events(stream)
    exported = [
        event for event in events if event["event"] == "report_exported"
    ]
    assert exported == [
        {
            "event": "report_exported",
            "paper_id": outcome.paper_id,
            "path": str(found[0].resolve()),
        }
    ]


def test_export_fallback_on_permission_error_keeps_paper_ok(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """导出写入抛 PermissionError 时发回退事件，该篇仍成功、后续继续。"""
    batch = _copy_batch(tmp_path)
    original_write_bytes = Path.write_bytes

    def fake_write_bytes(self: Path, data: bytes) -> int:
        """仅对 paper-2 的导出文件抛权限错误。"""
        if (
            self.name.startswith("paper-ethical-review-")
            and self.parent.name == "paper-2"
        ):
            raise PermissionError("denied by test")
        return original_write_bytes(self, data)

    monkeypatch.setattr(Path, "write_bytes", fake_write_bytes)
    emitter, stream = _new_emitter()
    summary = run_review(
        [batch],
        cfg=_cfg(),
        prompt=_PROMPT,
        output_dir=tmp_path / "reports",
        cache_root=tmp_path / "cache",
        llm_client=_make_client(),
        cloud_extractors={},
        export_in_place=True,
        emit=emitter,
    )
    assert summary.ok_count == 3
    assert summary.failed_count == 0
    events = _events(stream)
    fallbacks = [
        event for event in events if event["event"] == "export_fallback"
    ]
    assert len(fallbacks) == 1
    fallback_id = fallbacks[0]["paper_id"]
    assert "denied by test" in fallbacks[0]["reason"]
    exported = {
        event["paper_id"]
        for event in events
        if event["event"] == "report_exported"
    }
    assert len(exported) == 2
    assert fallback_id not in exported
    for name in ("paper-1", "paper-2", "paper-3"):
        files = _export_files(
            batch / name,
            r"paper-ethical-review-\d{8}-\d{6}\.md",
        )
        if name == "paper-2":
            assert files == []
        else:
            assert len(files) == 1
    fallback_outcome = next(
        item for item in summary.outcomes if item.paper_id == fallback_id
    )
    assert fallback_outcome.status == "ok"
    assert fallback_outcome.report_dir is not None
    assert (fallback_outcome.report_dir / "report.md").is_file()
    assert not any(event["event"] == "paper_failed" for event in events)


def test_failed_paper_without_report_emits_no_export_events(
    tmp_path: Path,
) -> None:
    """全批失败无 report.md 时不导出、不发导出相关事件。"""
    pdf = tmp_path / "broken.pdf"
    pdf.write_bytes(b"%PDF-1.4\nthis is not a valid pdf file\n%%EOF\n")
    export_dir = tmp_path / "exports"
    emitter, stream = _new_emitter()
    summary = run_review(
        [pdf],
        cfg=_cfg(),
        prompt=_PROMPT,
        output_dir=tmp_path / "reports",
        cache_root=tmp_path / "cache",
        llm_client=_make_client(),
        cloud_extractors={},
        export_dir=export_dir,
        emit=emitter,
    )
    assert summary.ok_count == 0
    assert summary.failed_count == 1
    assert not export_dir.exists()
    names = [event["event"] for event in _events(stream)]
    assert "report_exported" not in names
    assert "export_fallback" not in names


def _multi_page_pdf(pages: int) -> bytes:
    """生成多页文本充足的合成 PDF。

    Args:
        pages: 页数。

    Returns:
        PDF 字节。
    """
    specs = []
    for page_no in range(1, pages + 1):
        ops = tuple(
            _factory.TextOp(
                72,
                760 - line * 14,
                f"Page {page_no} line {line} " + "content " * 6 + "end.",
            )
            for line in range(10)
        )
        specs.append(_factory.PageSpec(ops=ops))
    return _factory.build_pdf(specs)


def test_partial_report_is_exported_before_paper_failed(
    tmp_path: Path,
) -> None:
    """部分交付报告同样导出，导出事件位于 report_written 之后。"""
    pdf = tmp_path / "paper.pdf"
    pdf.write_bytes(_multi_page_pdf(8))

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        if body["messages"][0]["content"] == MERGE_SYSTEM_PROMPT:
            return _chat_response()
        text = body["messages"][1]["content"]
        if "Page 8" in text:
            return httpx.Response(500, json={"error": "server down"})
        return _chat_response(_PARTIAL_CONTENT)

    emitter, stream = _new_emitter()
    summary = run_review(
        [pdf],
        cfg=_cfg(context_window=5250),
        prompt=_PROMPT,
        output_dir=tmp_path / "reports",
        cache_root=tmp_path / "cache",
        llm_client=_make_client(handler),
        cloud_extractors={},
        export_in_place=True,
        emit=emitter,
    )
    outcome = summary.outcomes[0]
    assert outcome.status == "failed"
    assert outcome.report_dir is not None
    found = _export_files(
        tmp_path,
        r"paper-ethical-review-\d{8}-\d{6}\.md",
    )
    assert len(found) == 1
    assert found[0].read_text(encoding="utf-8") == (
        outcome.report_dir / "report.md"
    ).read_text(encoding="utf-8")
    events = _events(stream)
    names = [event["event"] for event in events]
    assert names.index("report_written") < names.index("report_exported")
    assert names.index("report_exported") < names.index("paper_failed")
    failed = next(event for event in events if event["event"] == "paper_failed")
    assert failed["partial"] is True
    assert "paper_finished" not in names


def test_export_dir_is_read_only_style_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """单文件导出目录写入失败同样回退且该篇记成功。"""
    pdf = tmp_path / "paper.pdf"
    pdf.write_bytes(_factory.single_column_pdf())
    export_dir = tmp_path / "exports"
    original_write_bytes = Path.write_bytes

    def fail_write(self: Path, data: bytes) -> int:
        """对所有以 ethical-review 命名的导出文件抛权限错误。"""
        if "ethical-review" in self.name:
            raise PermissionError("read-only export dir")
        return original_write_bytes(self, data)

    monkeypatch.setattr(Path, "write_bytes", fail_write)
    emitter, stream = _new_emitter()
    summary = run_review(
        [pdf],
        cfg=_cfg(),
        prompt=_PROMPT,
        output_dir=tmp_path / "reports",
        cache_root=tmp_path / "cache",
        llm_client=_make_client(),
        cloud_extractors={},
        export_dir=export_dir,
        emit=emitter,
    )
    assert summary.ok_count == 1
    outcome = summary.outcomes[0]
    assert outcome.status == "ok"
    assert outcome.report_dir is not None
    assert (outcome.report_dir / "report.md").is_file()
    events = _events(stream)
    fallbacks = [
        event for event in events if event["event"] == "export_fallback"
    ]
    assert len(fallbacks) == 1
    assert "read-only export dir" in fallbacks[0]["reason"]
    assert not any(event["event"] == "report_exported" for event in events)
