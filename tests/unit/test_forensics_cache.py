"""seed 重放结果 sha256 缓存单元测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from paper_ethical_reviewer.forensics.cache import ForensicsCache
from paper_ethical_reviewer.forensics.schema import ReplayMatch

_KEY = "a" * 64
_VERSION = "seed-replay-v1"


def _sample_matches() -> list[ReplayMatch]:
    """构造样本匹配列表。

    Returns:
        含一条 A 级匹配的列表。
    """
    return [
        ReplayMatch(
            seed=42,
            generator="legacy",
            distribution="normal",
            offset=0,
            a=0.1,
            b=1.0,
            n=3,
            excess_bits=12.5,
            residuals=[0.0, 0.001, -0.001],
            grade="A",
        )
    ]


def test_get_miss_returns_none(tmp_path: Path) -> None:
    """未命中时返回 None。"""
    cache = ForensicsCache(tmp_path / "cache")
    assert cache.get(_KEY, _VERSION) is None


def test_put_get_roundtrip(tmp_path: Path) -> None:
    """写入后可原样读回匹配结果并生成 meta.json。"""
    cache = ForensicsCache(tmp_path / "cache")
    matches = _sample_matches()
    target = cache.put(_KEY, _VERSION, matches)
    assert target == tmp_path / "cache" / "forensics" / _KEY
    assert (target / "matches.json").is_file()
    meta = json.loads((target / "meta.json").read_text(encoding="utf-8"))
    assert meta["algorithm_version"] == _VERSION
    assert isinstance(meta["created_at"], str)
    loaded = cache.get(_KEY, _VERSION)
    assert loaded is not None
    assert [item.model_dump() for item in loaded] == [
        item.model_dump() for item in matches
    ]


def test_put_overwrites_and_leaves_no_temp_dirs(tmp_path: Path) -> None:
    """重复写入覆盖旧结果且不残留临时目录。"""
    cache = ForensicsCache(tmp_path / "cache")
    cache.put(_KEY, _VERSION, _sample_matches())
    updated = _sample_matches()
    updated[0] = updated[0].model_copy(update={"excess_bits": 99.0})
    cache.put(_KEY, _VERSION, updated)
    loaded = cache.get(_KEY, _VERSION)
    assert loaded is not None
    assert loaded[0].excess_bits == pytest.approx(99.0)
    parent = tmp_path / "cache" / "forensics"
    entries = sorted(item.name for item in parent.iterdir())
    assert entries == [_KEY]


def test_corrupted_matches_viewed_as_miss(tmp_path: Path) -> None:
    """matches.json 损坏或 schema 不符均视未命中。"""
    cache = ForensicsCache(tmp_path / "cache")
    target = cache.put(_KEY, _VERSION, _sample_matches())
    (target / "matches.json").write_text("{broken", encoding="utf-8")
    assert cache.get(_KEY, _VERSION) is None
    (target / "matches.json").write_text(
        json.dumps([{"seed": 42}]),
        encoding="utf-8",
    )
    assert cache.get(_KEY, _VERSION) is None
    (target / "matches.json").write_text(
        json.dumps({"not": "a list"}),
        encoding="utf-8",
    )
    assert cache.get(_KEY, _VERSION) is None


def test_corrupted_meta_viewed_as_miss(tmp_path: Path) -> None:
    """meta.json 缺失、损坏或时间非法均视未命中。"""
    cache = ForensicsCache(tmp_path / "cache")
    target = cache.put(_KEY, _VERSION, _sample_matches())
    (target / "meta.json").unlink()
    assert cache.get(_KEY, _VERSION) is None
    (target / "meta.json").write_text("not-json", encoding="utf-8")
    assert cache.get(_KEY, _VERSION) is None
    (target / "meta.json").write_text(
        json.dumps({"algorithm_version": _VERSION, "created_at": "not-a-date"}),
        encoding="utf-8",
    )
    assert cache.get(_KEY, _VERSION) is None


def test_algorithm_version_mismatch_viewed_as_miss(tmp_path: Path) -> None:
    """算法版本不一致时视未命中。"""
    cache = ForensicsCache(tmp_path / "cache")
    cache.put(_KEY, _VERSION, _sample_matches())
    assert cache.get(_KEY, "other-version") is None


@pytest.mark.parametrize(
    "key",
    [
        "",
        "a" * 63,
        "A" * 64,
        "../" + "a" * 61,
        "a" * 32 + "/" + "a" * 31,
        "g" * 64,
    ],
)
def test_unsafe_cache_key_rejected(tmp_path: Path, key: str) -> None:
    """非 64 位小写十六进制的键在读写时均抛 ValueError。"""
    cache = ForensicsCache(tmp_path / "cache")
    with pytest.raises(ValueError):
        cache.get(key, _VERSION)
    with pytest.raises(ValueError):
        cache.put(key, _VERSION, _sample_matches())
