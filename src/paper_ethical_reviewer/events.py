"""NDJSON 事件流输出，用于向 GUI 报告进度。"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, TextIO


class EventEmitter:
    """NDJSON 事件输出：每行一个 JSON 对象，UTF-8，立即 flush。"""

    def __init__(
        self,
        stream: TextIO | None = None,
        path: Path | None = None,
    ) -> None:
        """初始化事件发射器。

        Args:
            stream: 已打开的文本流；为 None 且未给 path 时使用 stdout。
            path: 输出文件路径；其父目录不存在时自动创建。
        """
        self._owns_stream = False
        if stream is not None:
            self._stream = stream
        elif path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            self._stream = path.open("w", encoding="utf-8", newline="\n")
            self._owns_stream = True
        else:
            self._stream = sys.stdout

    def emit(self, event: str, **fields: Any) -> None:
        """输出一条事件。

        Args:
            event: 事件名。
            **fields: 附加字段，与事件名一同序列化为一个 JSON 对象。
        """
        record: dict[str, Any] = {"event": event}
        record.update(fields)
        line = json.dumps(record, ensure_ascii=False)
        self._stream.write(line + "\n")
        self._stream.flush()

    def close(self) -> None:
        """关闭自持的文件流；外部传入的流或 stdout 不关闭。"""
        if self._owns_stream:
            self._stream.close()
            self._owns_stream = False


def create_emitter(spec: str | None) -> EventEmitter | None:
    """按命令行参数创建事件发射器。

    Args:
        spec: None 表示不输出事件；``"-"`` 表示输出到 stdout；
            其他值视为输出文件路径。

    Returns:
        创建的 EventEmitter；``spec`` 为 None 时返回 None。
    """
    if spec is None:
        return None
    if spec == "-":
        stdout = sys.stdout
        reconfigure = getattr(stdout, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass
        return EventEmitter(stream=stdout)
    return EventEmitter(path=Path(spec))
