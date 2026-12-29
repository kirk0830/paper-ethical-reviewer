"""抽取结果的 sha256 幂等缓存。

缓存目录结构为 ``<root>/extract/<pdf_sha256>/<backend>-<version>/``，
内含 ``document.md``（抽取出的 Markdown，UTF-8）与 ``meta.json``
（``backend``、``backend_version``、``pages``、``quality_ok``、
``warnings``、``created_at``）。写入先落到同父目录下的临时目录，再
原子改名替换目标目录；读取时任何缺失或损坏均视作未命中。
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path

from paper_ethical_reviewer.extract.base import ExtractionResult

_CACHE_SUBDIR = "extract"
_DOCUMENT_NAME = "document.md"
_META_NAME = "meta.json"
_UNSAFE_PATH_CHARS = frozenset('/\\:*?"<>|')


def _validate_segment(value: str, label: str) -> None:
    """校验路径片段是否为安全的单级目录名。

    Args:
        value: 待校验的路径片段。
        label: 用于错误消息的字段名。

    Raises:
        ValueError: 片段为空、含路径分隔符、含 ``..`` 或非法字符。
    """
    if not isinstance(value, str) or not value or value in {".", ".."}:
        raise ValueError(f"非法缓存键 {label}: {value!r}")
    if ".." in value or value != value.strip():
        raise ValueError(f"非法缓存键 {label}: {value!r}")
    if any(char in _UNSAFE_PATH_CHARS for char in value):
        raise ValueError(f"非法缓存键 {label}: {value!r}")
    if any(ord(char) < 32 for char in value):
        raise ValueError(f"非法缓存键 {label}: {value!r}")


def _utc_now_iso() -> str:
    """返回当前 UTC 时间的 ISO 8601 字符串（以 Z 结尾）。"""
    now = datetime.now(UTC).isoformat(timespec="seconds")
    return now.replace("+00:00", "Z")


def _parse_meta(
    meta: dict[str, object],
) -> tuple[str, str, int, bool, tuple[str, ...]] | None:
    """校验并解析缓存元数据。

    Args:
        meta: 由 ``meta.json`` 解析得到的字典。

    Returns:
        元组 ``(backend, backend_version, pages, quality_ok, warnings)``；
        任一字段缺失或类型错误时返回 None。
    """
    backend = meta.get("backend")
    backend_version = meta.get("backend_version")
    pages = meta.get("pages")
    quality_ok = meta.get("quality_ok")
    warnings = meta.get("warnings")
    created_at = meta.get("created_at")
    if not isinstance(backend, str) or not isinstance(backend_version, str):
        return None
    if not isinstance(pages, int) or isinstance(pages, bool):
        return None
    if not isinstance(quality_ok, bool):
        return None
    if not isinstance(warnings, list) or not all(
        isinstance(item, str) for item in warnings
    ):
        return None
    if not isinstance(created_at, str):
        return None
    try:
        datetime.fromisoformat(created_at)
    except ValueError:
        return None
    return (
        backend,
        backend_version,
        pages,
        quality_ok,
        tuple(warnings),
    )


def _remove_path(path: Path) -> None:
    """删除文件或目录，忽略不存在的路径。

    Args:
        path: 待删除路径。
    """
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    elif path.exists():
        path.unlink(missing_ok=True)


class ExtractCache:
    """以 PDF 内容 sha256 与后端版本为键的抽取结果缓存。"""

    def __init__(self, root: Path) -> None:
        """初始化缓存。

        Args:
            root: 缓存根目录，实际路径为
                ``<root>/extract/<pdf_sha256>/<backend>-<version>/``。
        """
        self._root = Path(root)

    def _target_dir(
        self,
        pdf_sha256: str,
        backend: str,
        version: str,
    ) -> Path:
        """校验缓存键并返回目标缓存目录。

        Args:
            pdf_sha256: PDF 内容 SHA-256 摘要。
            backend: 后端名。
            version: 后端版本字符串。

        Returns:
            目标缓存目录路径。

        Raises:
            ValueError: 任一缓存键不是安全路径片段。
        """
        _validate_segment(pdf_sha256, "pdf_sha256")
        _validate_segment(backend, "backend")
        _validate_segment(version, "version")
        return (
            self._root / _CACHE_SUBDIR / pdf_sha256 / (f"{backend}-{version}")
        )

    def get(
        self,
        pdf_sha256: str,
        backend: str,
        version: str,
    ) -> ExtractionResult | None:
        """读取缓存结果。

        Args:
            pdf_sha256: PDF 内容 SHA-256 摘要。
            backend: 后端名。
            version: 后端版本字符串。

        Returns:
            命中时返回还原的抽取结果；目录或文件缺失、元数据损坏或
            字段类型错误时返回 None。

        Raises:
            ValueError: 任一缓存键不是安全路径片段。
        """
        target = self._target_dir(pdf_sha256, backend, version)
        if not target.is_dir():
            return None
        try:
            meta_bytes = (target / _META_NAME).read_bytes()
            markdown = (target / _DOCUMENT_NAME).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        try:
            meta = json.loads(meta_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        if not isinstance(meta, dict):
            return None
        parsed = _parse_meta(meta)
        if parsed is None:
            return None
        stored_backend, stored_version, pages, quality_ok, warnings = parsed
        return ExtractionResult(
            markdown=markdown,
            pages=pages,
            backend=stored_backend,
            backend_version=stored_version,
            quality_ok=quality_ok,
            warnings=warnings,
        )

    def put(
        self,
        pdf_sha256: str,
        backend: str,
        version: str,
        result: ExtractionResult,
    ) -> Path:
        """写入缓存结果，目标已存在时以新结果覆盖。

        Args:
            pdf_sha256: PDF 内容 SHA-256 摘要。
            backend: 后端名。
            version: 后端版本字符串。
            result: 待缓存的抽取结果。

        Returns:
            目标缓存目录路径。

        Raises:
            ValueError: 任一缓存键不是安全路径片段。
        """
        target = self._target_dir(pdf_sha256, backend, version)
        parent = target.parent
        parent.mkdir(parents=True, exist_ok=True)
        temp_dir: Path | None = Path(
            tempfile.mkdtemp(prefix=".tmp-", dir=parent)
        )
        backup_dir: Path | None = None
        success = False
        try:
            meta = {
                "backend": result.backend,
                "backend_version": result.backend_version,
                "pages": result.pages,
                "quality_ok": result.quality_ok,
                "warnings": list(result.warnings),
                "created_at": _utc_now_iso(),
            }
            (temp_dir / _DOCUMENT_NAME).write_bytes(
                result.markdown.encode("utf-8")
            )
            meta_text = json.dumps(meta, ensure_ascii=False, indent=2) + "\n"
            (temp_dir / _META_NAME).write_bytes(meta_text.encode("utf-8"))
            if target.exists():
                backup_dir = parent / f".old-{uuid.uuid4().hex}"
                os.replace(target, backup_dir)
            try:
                os.replace(temp_dir, target)
            except OSError:
                if backup_dir is not None and backup_dir.exists():
                    os.replace(backup_dir, target)
                    backup_dir = None
                raise
            temp_dir = None
            success = True
            return target
        finally:
            if temp_dir is not None:
                _remove_path(temp_dir)
            if backup_dir is not None:
                if success:
                    _remove_path(backup_dir)
                elif not target.exists():
                    try:
                        os.replace(backup_dir, target)
                    except OSError:
                        _remove_path(backup_dir)
