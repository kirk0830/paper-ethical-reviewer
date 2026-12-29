"""常用种子集合：0–1023 与人类常打出的整数种子。"""

from __future__ import annotations

# 人类常用种子（含程序默认值），顺序与调研文档一致。
_HUMAN_SEEDS: tuple[int, ...] = (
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
)
_YEARS: tuple[int, ...] = tuple(range(1990, 2031))


def common_seeds() -> list[int]:
    """返回常用种子列表（去重保序）。

    覆盖 0–1023、人类常用种子（42/123/666/777/999/1234/12345/9999/
    31415/2³¹−1/5489/123456789/2000000）与年份 1990–2030。

    Returns:
        去重后的种子列表，范围均在 0 至 2³²−1 内。
    """
    seeds: list[int] = list(range(1024))
    seeds.extend(_HUMAN_SEEDS)
    seeds.extend(_YEARS)
    return list(dict.fromkeys(seeds))
