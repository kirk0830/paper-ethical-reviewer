"""seed 重放结果的 sha256 幂等缓存。

缓存目录结构为 ``<root>/forensics/<key>/``，内含 ``matches.json``
（匹配结果 JSON 数组）与 ``meta.json``（``algorithm_version`` 与
``created_at``）。写入先落到同父目录下的临时目录，再原子改名替换；
读取时任何缺失或损坏均视作未命中。
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from paper_ethical_reviewer.forensics.schema import ReplayMatch

_CACHE_SUBDIR = "forensics"
_MATCHES_NAME = "matches.json"
_META_NAME = "meta.json"
_HEX_DIGITS = frozenset("0123456789abcdef")


def _validate_key(key: str) -> None:
    """校验缓存键是否为安全的 64 位小写十六进制 sha256。

    Args:
        key: 待校验的缓存键。

    Raises:
        ValueError: 键为空、非字符串、长度或字符非法。
    """
    if not isinstance(key, str) or len(key) != 64:
        raise ValueError(f"非法缓存键 key: {key!r}")
    if any(char not in _HEX_DIGITS for char in key):
        raise ValueError(f"非法缓存键 key: {key!r}")


def _utc_now_iso() -> str:
    """返回当前 UTC 时间的 ISO 8601 字符串（以 Z 结尾）。"""
    now = datetime.now(UTC).isoformat(timespec="seconds")
    return now.replace("+00:00", "Z")


def _remove_path(path: Path) -> None:
    """删除文件或目录，忽略不存在的路径。

    Args:
        path: 待删除路径。
    """
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    elif path.exists():
        path.unlink(missing_ok=True)


class ForensicsCache:
    """以规范化输入与算法版本的 sha256 为键的重放结果缓存。"""

    def __init__(self, root: Path) -> None:
        """初始化缓存。

        Args:
            root: 缓存根目录，实际路径为 ``<root>/forensics/<key>/``。
        """
        self._root = Path(root)

    def _target_dir(self, key: str) -> Path:
        """校验缓存键并返回目标缓存目录。

        Args:
            key: 64 位小写十六进制 sha256 缓存键。

        Returns:
            目标缓存目录路径。

        Raises:
            ValueError: 缓存键不安全。
        """
        _validate_key(key)
        return self._root / _CACHE_SUBDIR / key

    def get(
        self,
        key: str,
        algorithm_version: str,
    ) -> list[ReplayMatch] | None:
        """读取缓存结果。

        Args:
            key: 缓存键（sha256 十六进制）。
            algorithm_version: 当前算法版本，与元数据不一致时视未命中。

        Returns:
            命中时返回还原的匹配列表；缺失、损坏、版本不符或 schema
            校验失败时返回 None。

        Raises:
            ValueError: 缓存键不安全。
        """
        target = self._target_dir(key)
        if not target.is_dir():
            return None
        try:
            meta_bytes = (target / _META_NAME).read_bytes()
            matches_bytes = (target / _MATCHES_NAME).read_bytes()
        except OSError:
            return None
        try:
            meta = json.loads(meta_bytes.decode("utf-8"))
            raw_matches = json.loads(matches_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        if not isinstance(meta, dict):
            return None
        if meta.get("algorithm_version") != algorithm_version:
            return None
        created_at = meta.get("created_at")
        if not isinstance(created_at, str):
            return None
        try:
            datetime.fromisoformat(created_at)
        except ValueError:
            return None
        if not isinstance(raw_matches, list):
            return None
        try:
            return [ReplayMatch.model_validate(item) for item in raw_matches]
        except ValidationError:
            return None

    def put(
        self,
        key: str,
        algorithm_version: str,
        matches: list[ReplayMatch],
    ) -> Path:
        """原子写入缓存结果，目标已存在时以新结果覆盖。

        Args:
            key: 缓存键（sha256 十六进制）。
            algorithm_version: 算法版本字符串。
            matches: 待缓存的匹配结果列表。

        Returns:
            目标缓存目录路径。

        Raises:
            ValueError: 缓存键不安全。
        """
        target = self._target_dir(key)
        parent = target.parent
        parent.mkdir(parents=True, exist_ok=True)
        temp_dir: Path | None = Path(
            tempfile.mkdtemp(prefix=".tmp-", dir=parent)
        )
        backup_dir: Path | None = None
        success = False
        try:
            meta = {
                "algorithm_version": algorithm_version,
                "created_at": _utc_now_iso(),
            }
            matches_text = (
                json.dumps(
                    [item.model_dump() for item in matches],
                    ensure_ascii=False,
                    allow_nan=False,
                )
                + "\n"
            )
            meta_text = json.dumps(meta, ensure_ascii=False, indent=2) + "\n"
            (temp_dir / _MATCHES_NAME).write_bytes(matches_text.encode("utf-8"))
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
