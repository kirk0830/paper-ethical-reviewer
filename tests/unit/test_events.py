"""events 模块单元测试。"""

import io
import json
from pathlib import Path

from paper_ethical_reviewer.events import EventEmitter, create_emitter


def test_emit_writes_ndjson_lines() -> None:
    """多条事件可逐行 JSON 解析。"""
    stream = io.StringIO()
    emitter = EventEmitter(stream=stream)
    emitter.emit("run_started", total=3)
    emitter.emit("paper_finished", status="ok", pages=12)
    lines = stream.getvalue().splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    second = json.loads(lines[1])
    assert first == {"event": "run_started", "total": 3}
    assert second == {
        "event": "paper_finished",
        "status": "ok",
        "pages": 12,
    }


def test_chinese_not_escaped() -> None:
    """中文按 UTF-8 原样输出而不转义。"""
    stream = io.StringIO()
    emitter = EventEmitter(stream=stream)
    emitter.emit("paper_started", title="论文标题")
    raw = stream.getvalue()
    assert "论文标题" in raw
    assert "\\u" not in raw
    parsed = json.loads(raw.strip())
    assert parsed["title"] == "论文标题"


def test_emit_flushes_immediately() -> None:
    """每条事件写出后立即 flush。"""

    class FlushRecorder(io.StringIO):
        def __init__(self) -> None:
            super().__init__()
            self.flush_count = 0

        def flush(self) -> None:
            self.flush_count += 1
            super().flush()

    stream = FlushRecorder()
    emitter = EventEmitter(stream=stream)
    emitter.emit("a")
    emitter.emit("b")
    assert stream.flush_count == 2


def test_path_creates_parent_and_writes_utf8(tmp_path: Path) -> None:
    """文件路径自动建父目录并以 UTF-8 写入。"""
    path = tmp_path / "deep" / "nested" / "events.ndjson"
    emitter = EventEmitter(path=path)
    emitter.emit("extract_finished", backend="pypdfium2", note="中文")
    emitter.close()
    text = path.read_text(encoding="utf-8")
    record = json.loads(text)
    assert record["event"] == "extract_finished"
    assert record["note"] == "中文"


def test_default_stream_is_stdout(capsys) -> None:
    """未提供 stream 与 path 时写到 stdout。"""
    emitter = EventEmitter()
    emitter.emit("hello")
    captured = capsys.readouterr()
    assert json.loads(captured.out.strip()) == {"event": "hello"}


def test_create_emitter_none() -> None:
    """参数为 None 时返回 None。"""
    assert create_emitter(None) is None


def test_create_emitter_dash_uses_stdout(capsys) -> None:
    """参数为 '-' 时输出到 stdout。"""
    emitter = create_emitter("-")
    assert emitter is not None
    emitter.emit("ping", n=1)
    captured = capsys.readouterr()
    assert json.loads(captured.out.strip()) == {"event": "ping", "n": 1}


def test_create_emitter_file(tmp_path: Path) -> None:
    """参数为路径时写入对应文件。"""
    path = tmp_path / "sub" / "ev.ndjson"
    emitter = create_emitter(str(path))
    assert emitter is not None
    emitter.emit("paper_failed", error="boom")
    emitter.close()
    record = json.loads(path.read_text(encoding="utf-8"))
    assert record == {"event": "paper_failed", "error": "boom"}
