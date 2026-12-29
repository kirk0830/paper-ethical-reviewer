"""取证评分函数（容差、p 值、富余 bits、分级）单元测试。"""

from __future__ import annotations

import math

import pytest

from paper_ethical_reviewer.forensics.scoring import (
    excess_bits,
    grade,
    single_value_pvalue,
    tolerance,
)


def test_tolerance_uses_rounding_or_range_floor() -> None:
    """容差取打印舍入与值域下限两者较大值。"""
    assert tolerance(2, 1.0) == pytest.approx(1.5e-2)
    assert tolerance(4, 1.0) == pytest.approx(1.5e-4)
    assert tolerance(2, 1000.0) == pytest.approx(1e-1)
    assert tolerance(0, 0.0) == pytest.approx(1.5)


def test_tolerance_rejects_invalid_arguments() -> None:
    """负精度或负/非有限值域被拒绝。"""
    with pytest.raises(ValueError):
        tolerance(-1, 1.0)
    with pytest.raises(ValueError):
        tolerance(2, -1.0)
    with pytest.raises(ValueError):
        tolerance(2, float("nan"))


def test_single_value_pvalue_formula_and_clamp() -> None:
    """单值巧合概率符合 2·tol/(sd·√2π)，上限截断为 1。"""
    tol = 0.015
    sd = 1.0
    expected = 2.0 * tol / (sd * math.sqrt(2.0 * math.pi))
    assert single_value_pvalue(tol, sd) == pytest.approx(expected)
    assert single_value_pvalue(5.0, 1.0) == 1.0


def test_single_value_pvalue_rejects_non_positive() -> None:
    """非正 tol 或 sd 被拒绝。"""
    with pytest.raises(ValueError):
        single_value_pvalue(0.0, 1.0)
    with pytest.raises(ValueError):
        single_value_pvalue(0.01, 0.0)


def test_excess_bits_formula_and_monotonicity() -> None:
    """富余 bits 符合公式，且随 n 增大、随 p 减小而增大。"""
    n = 20
    p_value = 0.01
    space = 1e6
    expected = (n - 2) * math.log2(1.0 / p_value) - math.log2(space)
    assert excess_bits(n, p_value, space) == pytest.approx(expected)
    assert excess_bits(n + 1, p_value, space) > excess_bits(n, p_value, space)
    assert excess_bits(n, p_value / 10, space) > excess_bits(n, p_value, space)


def test_excess_bits_short_block_is_zero_or_negative() -> None:
    """n≤2 时富余 bits 为零或负。"""
    assert excess_bits(2, 0.01, 1.0) == pytest.approx(0.0)
    assert excess_bits(1, 0.01, 1.0) < 0
    assert excess_bits(2, 0.01, 1e6) < 0


def test_excess_bits_rejects_invalid_arguments() -> None:
    """非法参数被拒绝。"""
    with pytest.raises(ValueError):
        excess_bits(-1, 0.01, 1.0)
    with pytest.raises(ValueError):
        excess_bits(10, 0.0, 1.0)
    with pytest.raises(ValueError):
        excess_bits(10, 1.5, 1.0)
    with pytest.raises(ValueError):
        excess_bits(10, 0.01, 0.5)


def test_higher_precision_gives_smaller_tolerance_and_more_bits() -> None:
    """打印精度越高，容差越小、单值 p 越小、富余 bits 越大。"""
    tol_2 = tolerance(2, 1.0)
    tol_4 = tolerance(4, 1.0)
    assert tol_4 < tol_2
    p_2 = single_value_pvalue(tol_2, 1.0)
    p_4 = single_value_pvalue(tol_4, 1.0)
    assert p_4 < p_2
    assert excess_bits(20, p_4, 1e6) > excess_bits(20, p_2, 1e6)


@pytest.mark.parametrize(
    "n,bits,expected",
    [
        (20, 30.0, "A"),
        (25, 30.0, "A"),
        (12, 44.0, "A"),
        (19, 44.0, "A"),
        (19, 43.9, "B"),
        (12, 43.9, "B"),
        (8, 20.0, "B"),
        (8, 19.9, "C"),
        (7, 100.0, "C"),
        (11, 44.0, "B"),
        (20, 29.9, "C"),
        (30, 0.0, "C"),
    ],
)
def test_grade_threshold_boundaries(
    n: int,
    bits: float,
    expected: str,
) -> None:
    """分级阈值边界（A/B/C）判定正确。"""
    assert grade(n, bits) == expected


def test_grade_is_monotonic_in_bits_and_short_block_length() -> None:
    """固定块长下提高 bits 不降低分级；8≤n<20 内增长块长不降级。"""
    ranks = {"C": 0, "B": 1, "A": 2}
    for n in (8, 12, 20, 30):
        previous = 0
        for bits in (0.0, 19.9, 20.0, 29.9, 30.0, 43.9, 44.0, 60.0):
            current = ranks[grade(n, bits)]
            assert current >= previous
            previous = current
    for bits in (25.0, 40.0):
        previous = 0
        for n in range(8, 20):
            current = ranks[grade(n, bits)]
            assert current >= previous
            previous = current
