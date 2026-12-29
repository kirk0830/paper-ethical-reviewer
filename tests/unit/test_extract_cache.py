"""sha256 抽取缓存单元测试。"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from paper_ethical_reviewer.extract.base import ExtractionResult
from paper_ethical_reviewer.extract.cache import ExtractCache

_SHA = "a" * 64
_BACKEND = "pypdfium2"
_VERSION = "1"


def _sample_result(
    markdown: str = "# 标题\n\n<!-- page: 1 -->\n正文内容",
    pages: int = 2,
    quality_ok: bool = False,
    warnings: tuple[str, ...] = ("low_text_pages: 2",),
) -> ExtractionResult:
    """构造一个缓存用抽取结果样本。

    Args:
        markdown: Markdown 文本。
        pages: 页数。
        quality_ok: 质量结论。
        warnings: 告警元组。

    Returns:
        抽取结果实例。
    """
    return ExtractionResult(
        markdown=markdown,
        pages=pages,
        backend=_BACKEND,
        backend_version=_VERSION,
        quality_ok=quality_ok,
        warnings=warnings,
    )


def _target(root: Path) -> Path:
    """返回样本键对应的目标目录。

    Args:
        root: 缓存根目录。

    Returns:
        目标目录路径。
    """
    return root / "extract" / _SHA / f"{_BACKEND}-{_VERSION}"


def test_get_miss_returns_none(tmp_path: Path) -> None:
    """未命中时返回 None。"""
    cache = ExtractCache(tmp_path / "cache")
    assert cache.get(_SHA, _BACKEND, _VERSION) is None


def test_put_get_roundtrip(tmp_path: Path) -> None:
    """写入后读取往返一致，含 warnings 元组与 meta 字段。"""
    root = tmp_path / "cache"
    cache = ExtractCache(root)
    result = _sample_result()
    target = cache.put(_SHA, _BACKEND, _VERSION, result)
    assert target == _target(root)
    assert (target / "document.md").read_text(encoding="utf-8") == (
        result.markdown
    )
    raw_meta = json.loads((target / "meta.json").read_text(encoding="utf-8"))
    assert raw_meta["backend"] == _BACKEND
    assert raw_meta["backend_version"] == _VERSION
    assert raw_meta["pages"] == result.pages
    assert raw_meta["quality_ok"] is False
    assert raw_meta["warnings"] == ["low_text_pages: 2"]
    created_at = raw_meta["created_at"]
    assert isinstance(created_at, str)
    assert created_at.endswith("Z")
    parsed = datetime.fromisoformat(created_at)
    assert parsed.tzinfo is not None
    loaded = cache.get(_SHA, _BACKEND, _VERSION)
    assert loaded == result
    assert isinstance(loaded.warnings, tuple)


def test_roundtrip_success_result(tmp_path: Path) -> None:
    """quality_ok=True 且无告警的结果也可往返。"""
    cache = ExtractCache(tmp_path)
    result = _sample_result(
        markdown="",
        pages=1,
        quality_ok=True,
        warnings=(),
    )
    cache.put(_SHA, _BACKEND, _VERSION, result)
    assert cache.get(_SHA, _BACKEND, _VERSION) == result


def test_put_overwrites_existing(tmp_path: Path) -> None:
    """重复写入覆盖旧结果且不保留临时目录。"""
    root = tmp_path / "cache"
    cache = ExtractCache(root)
    first = _sample_result(markdown="old", pages=1, quality_ok=True)
    second = _sample_result(markdown="new", pages=3, warnings=("w",))
    cache.put(_SHA, _BACKEND, _VERSION, first)
    target = cache.put(_SHA, _BACKEND, _VERSION, second)
    assert (target / "document.md").read_text(encoding="utf-8") == "new"
    assert cache.get(_SHA, _BACKEND, _VERSION) == second
    names = {path.name for path in target.parent.iterdir()}
    assert names == {f"{_BACKEND}-{_VERSION}"}


@pytest.mark.parametrize(
    "mode",
    [
        "bad_json",
        "not_dict",
        "missing_pages",
        "pages_wrong_type",
        "quality_wrong_type",
        "warnings_wrong_type",
        "missing_created_at",
        "bad_created_at",
        "missing_meta",
        "missing_document",
        "missing_dir",
    ],
)
def test_corrupted_cache_returns_none(tmp_path: Path, mode: str) -> None:
    """损坏或缺失的缓存文件视作未命中返回 None。

    Args:
        tmp_path: pytest 临时目录。
        mode: 破坏方式。
    """
    root = tmp_path / "cache"
    cache = ExtractCache(root)
    target = cache.put(_SHA, _BACKEND, _VERSION, _sample_result())
    meta_path = target / "meta.json"
    if mode == "bad_json":
        meta_path.write_text("{bad json", encoding="utf-8")
    elif mode == "not_dict":
        meta_path.write_text("[]", encoding="utf-8")
    else:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if mode == "missing_pages":
            del meta["pages"]
        elif mode == "pages_wrong_type":
            meta["pages"] = "2"
        elif mode == "quality_wrong_type":
            meta["quality_ok"] = 1
        elif mode == "warnings_wrong_type":
            meta["warnings"] = "low_text_pages: 2"
        elif mode == "missing_created_at":
            del meta["created_at"]
        elif mode == "bad_created_at":
            meta["created_at"] = "not-a-date"
        meta_path.write_text(
            json.dumps(meta, ensure_ascii=False), encoding="utf-8"
        )
        if mode == "missing_meta":
            meta_path.unlink()
        elif mode == "missing_document":
            (target / "document.md").unlink()
    if mode == "missing_dir":
        for child in target.iterdir():
            child.unlink()
        target.rmdir()
    assert cache.get(_SHA, _BACKEND, _VERSION) is None


_INVALID_KEYS = [
    ("../evil", _BACKEND, _VERSION),
    ("abc/def", _BACKEND, _VERSION),
    ("abc", "a/b", _VERSION),
    ("abc", _BACKEND, "1\\2"),
    ("abc", "..", _VERSION),
    ("abc", _BACKEND, ".."),
    ("a..b", _BACKEND, _VERSION),
    ("", _BACKEND, _VERSION),
    ("abc", "", _VERSION),
    ("abc", _BACKEND, ""),
    ("abc", _BACKEND, "1:2"),
]


@pytest.mark.parametrize(("sha", "backend", "version"), _INVALID_KEYS)
def test_get_rejects_unsafe_keys(
    tmp_path: Path,
    sha: str,
    backend: str,
    version: str,
) -> None:
    """读取时拒绝含路径分隔符或 .. 的缓存键。"""
    cache = ExtractCache(tmp_path)
    with pytest.raises(ValueError):
        cache.get(sha, backend, version)


@pytest.mark.parametrize(("sha", "backend", "version"), _INVALID_KEYS)
def test_put_rejects_unsafe_keys(
    tmp_path: Path,
    sha: str,
    backend: str,
    version: str,
) -> None:
    """写入时拒绝含路径分隔符或 .. 的缓存键且不创建目录。"""
    root = tmp_path / "cache"
    cache = ExtractCache(root)
    with pytest.raises(ValueError):
        cache.put(sha, backend, version, _sample_result())
    assert not root.exists()


def test_no_temp_directories_left(tmp_path: Path) -> None:
    """写入与覆盖写后 root 下不残留临时目录。"""
    root = tmp_path / "cache"
    cache = ExtractCache(root)
    cache.put(_SHA, _BACKEND, _VERSION, _sample_result())
    cache.put(_SHA, _BACKEND, _VERSION, _sample_result(markdown="new"))
    cache.put("b" * 64, "mineru-api", "2", _sample_result())
    relative = {path.relative_to(root).as_posix() for path in root.rglob("*")}
    expected = {
        "extract",
        f"extract/{_SHA}",
        f"extract/{_SHA}/{_BACKEND}-{_VERSION}",
        f"extract/{_SHA}/{_BACKEND}-{_VERSION}/document.md",
        f"extract/{_SHA}/{_BACKEND}-{_VERSION}/meta.json",
        f"extract/{'b' * 64}",
        f"extract/{'b' * 64}/mineru-api-2",
        f"extract/{'b' * 64}/mineru-api-2/document.md",
        f"extract/{'b' * 64}/mineru-api-2/meta.json",
    }
    assert relative == expected
    for path in root.rglob("*"):
        assert not path.name.startswith(".tmp-")
        assert not path.name.startswith(".old-")
