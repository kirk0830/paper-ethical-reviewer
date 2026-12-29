"""seed 重放取证的容差、巧合概率、富余 bits 与分级阈值。"""

from __future__ import annotations

import math

from paper_ethical_reviewer.forensics.schema import ReplayGrade

# 分级阈值常量集中定义，便于上层集成调整。
GRADE_A_MIN_N = 20
GRADE_A_MIN_BITS = 30.0
GRADE_A_ALT_MIN_N = 12
GRADE_A_ALT_MIN_BITS = 44.0
GRADE_B_MIN_N = 8
GRADE_B_MIN_BITS = 20.0

_ROUNDING_FACTOR = 1.5
_RANGE_FLOOR = 1e-4
_SQRT_TWO_PI = math.sqrt(2.0 * math.pi)


def tolerance(precision: int, value_range: float) -> float:
    """计算逐点吻合的舍入容差。

    Args:
        precision: 数值打印的小数位（≥0）。
        value_range: 数值序列值域（max − min，≥0）。

    Returns:
        容差 ``max(1.5×10⁻precision, 1e-4×value_range)``。

    Raises:
        ValueError: precision 为负、value_range 非有限或为负。
    """
    if precision < 0:
        raise ValueError("precision 不得为负")
    if not math.isfinite(value_range) or value_range < 0:
        raise ValueError("value_range 必须为非负有限数值")
    return max(
        _ROUNDING_FACTOR * 10.0 ** (-precision),
        _RANGE_FLOOR * value_range,
    )


def single_value_pvalue(tol: float, sd: float) -> float:
    """计算单个数值落入容差带的巧合概率。

    Args:
        tol: 容差（>0）。
        sd: 数值序列标准差（>0）。

    Returns:
        单值巧合概率 ``2·tol/(sd·√(2π))``，上限截断为 1.0。

    Raises:
        ValueError: tol 或 sd 非正、非有限。
    """
    if not math.isfinite(tol) or tol <= 0:
        raise ValueError("tol 必须为正有限数值")
    if not math.isfinite(sd) or sd <= 0:
        raise ValueError("sd 必须为正有限数值")
    p_value = 2.0 * tol / (sd * _SQRT_TWO_PI)
    return min(1.0, p_value)


def excess_bits(n: int, p_value: float, search_space: float) -> float:
    """计算扣除搜索空间后的富余证据量（bits）。

    Args:
        n: 匹配块长度（点数，两点被仿射拟合消耗）。
        p_value: 单值巧合概率（0 < p_value ≤ 1）。
        search_space: 搜索空间大小（≥1）。

    Returns:
        ``(n−2)·log₂(1/p_value) − log₂(search_space)``；n≤2 时为零或负。

    Raises:
        ValueError: 参数越界。
    """
    if n < 0:
        raise ValueError("n 不得为负")
    if not math.isfinite(p_value) or not 0 < p_value <= 1:
        raise ValueError("p_value 必须满足 0 < p_value ≤ 1")
    if not math.isfinite(search_space) or search_space < 1:
        raise ValueError("search_space 必须 ≥ 1")
    return (n - 2) * math.log2(1.0 / p_value) - math.log2(search_space)


def grade(n: int, bits: float) -> ReplayGrade:
    """根据块长度与富余 bits 判定证据分级。

    规则：A 为 n≥20 且 ≥30 bits，或 n≥12 且 ≥44 bits；B 为
    8≤n<20 且 ≥20 bits；其余为 C（含 n≥20 但未达 A 阈值者）。

    Args:
        n: 匹配块长度（点数）。
        bits: 富余证据量（bits）。

    Returns:
        ``"A"``、``"B"`` 或 ``"C"``。
    """
    if (n >= GRADE_A_MIN_N and bits >= GRADE_A_MIN_BITS) or (
        n >= GRADE_A_ALT_MIN_N and bits >= GRADE_A_ALT_MIN_BITS
    ):
        return "A"
    if GRADE_B_MIN_N <= n < GRADE_A_MIN_N and bits >= GRADE_B_MIN_BITS:
        return "B"
    return "C"
