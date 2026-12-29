"""常用种子集合单元测试。"""

from __future__ import annotations

from paper_ethical_reviewer.forensics.schema import MAX_SEED
from paper_ethical_reviewer.forensics.seeds import common_seeds


def test_common_seeds_covers_range_and_human_seeds() -> None:
    """覆盖 0–1023、人类常用种子与年份 1990–2030。"""
    seeds = common_seeds()
    assert all(0 <= seed <= MAX_SEED for seed in seeds)
    assert set(range(1024)).issubset(seeds)
    for seed in (
        42,
        123,
        666,
        777,
        999,
        1234,
        12345,
        9999,
        31415,
        2**31 - 1,
        5489,
        123456789,
        2000000,
        1990,
        2026,
        2030,
    ):
        assert seed in seeds


def test_common_seeds_unique_and_order_stable() -> None:
    """种子去重且顺序确定（重复调用一致）。"""
    first = common_seeds()
    second = common_seeds()
    assert first == second
    assert len(first) == len(set(first))
    assert first[:1024] == list(range(1024))
