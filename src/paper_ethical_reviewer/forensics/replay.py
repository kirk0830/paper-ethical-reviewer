"""seed 重放核心：枚举常用种子、仿射拟合、块生长与证据评分。"""

from __future__ import annotations

import math

import numpy as np
import numpy.typing as npt

from paper_ethical_reviewer.forensics.schema import (
    CandidateSequence,
    DistributionName,
    GeneratorName,
    ReplayGrade,
    ReplayHypothesis,
    ReplayMatch,
)
from paper_ethical_reviewer.forensics.scoring import (
    GRADE_B_MIN_N,
    excess_bits,
    grade,
    single_value_pvalue,
    tolerance,
)

ALGORITHM_VERSION = "seed-replay-v1"
_MIN_FIT_POINTS = 3
_MAX_CANDIDATES = 64
_MAX_REFINE_STEPS = 8
_SCREEN_CHUNK = 1_000_000
_GRADE_RANK: dict[str, int] = {"C": 0, "B": 1, "A": 2}


def _generate_stream(
    generator: GeneratorName,
    distribution: DistributionName,
    seed: int,
    length: int,
) -> npt.NDArray[np.float64]:
    """按生成器与分布族生成标准随机流。

    Args:
        generator: 生成器族（legacy 或 pcg64）。
        distribution: 分布族（uniform 或 normal）。
        seed: 随机种子。
        length: 需要生成的抽样数。

    Returns:
        长度为 ``length`` 的标准随机流（uniform 为 [0,1)，normal 为
        标准正态）。legacy normal 的奇偶对齐由后续任意偏移窗口覆盖。
    """
    if generator == "legacy":
        state = np.random.RandomState(seed)
        if distribution == "normal":
            return state.standard_normal(length)
        return state.random_sample(length)
    rng = np.random.default_rng(seed)
    if distribution == "normal":
        return rng.standard_normal(length)
    return rng.random(length)


def _fit_affine(
    y: npt.NDArray[np.float64],
    z: npt.NDArray[np.float64],
) -> tuple[float, float] | None:
    """最小二乘拟合仿射模型 value ≈ a + b·z。

    Args:
        y: 观测数值序列。
        z: 对应标准流片段。

    Returns:
        ``(a, b)``；当 z 方差退化或参数非有限时返回 None。
    """
    n = y.size
    mean_y = float(y.mean())
    mean_z = float(z.mean())
    dz = z - mean_z
    var_z = float(dz @ dz)
    if not math.isfinite(var_z) or var_z <= 1e-12 * n:
        return None
    dy = y - mean_y
    b = float(dz @ dy) / var_z
    a = mean_y - b * mean_z
    if not (math.isfinite(a) and math.isfinite(b)):
        return None
    return a, b


def _longest_true_run(mask: npt.NDArray[np.bool_]) -> tuple[int, int] | None:
    """查找布尔掩码中最长的连续 True 区间（并列取靠前者）。

    Args:
        mask: 一维布尔数组。

    Returns:
        ``(start, end)``（左闭右开）；无 True 时返回 None。
    """
    best_start = 0
    best_len = 0
    run_start = -1
    for index, flag in enumerate(mask.tolist()):
        if flag:
            if run_start < 0:
                run_start = index
        elif run_start >= 0:
            length = index - run_start
            if length > best_len:
                best_start, best_len = run_start, length
            run_start = -1
    if run_start >= 0:
        length = mask.size - run_start
        if length > best_len:
            best_start, best_len = run_start, length
    if best_len == 0:
        return None
    return best_start, best_start + best_len


def _screen_offsets(
    stream: npt.NDArray[np.float64],
    values: npt.NDArray[np.float64],
    tol: float,
    max_offset: int,
    min_block: int,
) -> list[int]:
    """向量化筛选可能存在吻合块的流偏移候选。

    对每个偏移用整段数值做仿射最小二乘拟合，统计残差在容差内的
    点数；返回达标偏移中点数最多的若干候选（确定性排序）。

    Args:
        stream: 完整生成流（长度 max_offset + len(values)）。
        values: 待比对数值序列。
        tol: 逐点残差容差。
        max_offset: 偏移搜索上限（含端点）。
        min_block: 候选所需的最少容差内点数。

    Returns:
        候选偏移列表，最多 ``_MAX_CANDIDATES`` 个。
    """
    m = values.size
    n_offsets = max_offset + 1
    cumsum = np.concatenate(([0.0], np.cumsum(stream)))
    cumsum_sq = np.concatenate(([0.0], np.cumsum(stream * stream)))
    sum_z = cumsum[m:] - cumsum[:-m]
    sum_z2 = cumsum_sq[m:] - cumsum_sq[:-m]
    sum_zy = np.correlate(stream, values, mode="valid")
    sum_y = float(values.sum())
    den = sum_z2 - sum_z * sum_z / m
    valid = den > 1e-12 * m
    slope = np.zeros(n_offsets, dtype=np.float64)
    np.divide(
        sum_zy - sum_z * sum_y / m,
        den,
        out=slope,
        where=valid,
    )
    intercept = np.where(valid, (sum_y - slope * sum_z) / m, 0.0)
    windows = np.lib.stride_tricks.sliding_window_view(stream, m)
    counts = np.zeros(n_offsets, dtype=np.int64)
    step = max(1, _SCREEN_CHUNK // m)
    for start in range(0, n_offsets, step):
        end = min(n_offsets, start + step)
        window = windows[start:end]
        resid = (
            values[None, :]
            - intercept[start:end, None]
            - slope[start:end, None] * window
        )
        chunk_counts = (np.abs(resid) <= tol).sum(axis=1)
        chunk_counts[~valid[start:end]] = 0
        counts[start:end] = chunk_counts
    indices = np.flatnonzero(counts >= min_block)
    if indices.size == 0:
        return []
    order = np.lexsort((indices, -counts[indices]))
    return [int(i) for i in indices[order][:_MAX_CANDIDATES]]


def _refine_block(
    values: npt.NDArray[np.float64],
    window: npt.NDArray[np.float64],
    tol: float,
    min_block: int,
) -> tuple[float, float, int, int, npt.NDArray[np.float64]] | None:
    """在给定流窗口上迭代重拟合，生长出最长吻合块。

    Args:
        values: 待比对数值序列。
        window: 与 values 等长的流窗口。
        tol: 逐点残差容差。
        min_block: 接受匹配块的最小长度。

    Returns:
        ``(a, b, start, end, residuals)``；无达标块时返回 None。
    """
    fit = _fit_affine(values, window)
    if fit is None:
        return None
    a, b = fit
    resid = values - (a + b * window)
    run = _longest_true_run(np.abs(resid) <= tol)
    if run is None or run[1] - run[0] < min_block:
        return None
    for _ in range(_MAX_REFINE_STEPS):
        start, end = run
        sub_fit = _fit_affine(values[start:end], window[start:end])
        if sub_fit is None:
            break
        sub_a, sub_b = sub_fit
        sub_resid = values - (sub_a + sub_b * window)
        new_run = _longest_true_run(np.abs(sub_resid) <= tol)
        if new_run is None:
            break
        if new_run == run:
            a, b, resid, run = sub_a, sub_b, sub_resid, new_run
            break
        if new_run[1] - new_run[0] <= end - start:
            break
        a, b, resid, run = sub_a, sub_b, sub_resid, new_run
    start, end = run
    if end - start < min_block:
        return None
    block_resid = values[start:end] - (a + b * window[start:end])
    return a, b, start, end, block_resid


def replay_sequence(
    values: CandidateSequence,
    hyp: ReplayHypothesis,
    min_grade: ReplayGrade = "B",
) -> list[ReplayMatch]:
    """对单条候选数值序列做 seed 重放搜索。

    枚举假设中的每个种子，生成标准流，在 ``0..max_offset`` 偏移内滑窗
    做仿射最小二乘拟合，按舍入容差寻找最长连续吻合块，计算富余 bits
    与 A/B/C 分级，返回达到 ``min_grade`` 的匹配（按 excess_bits 降序）。

    Args:
        values: 候选数值序列（长度不超过 ``hyp.max_points``）。
        hyp: 假设参数（生成器、分布、种子、精度、偏移上限等）。
        min_grade: 返回匹配的最低分级（默认 ``"B"``，可设 ``"C"``）。

    Returns:
        达标匹配列表，按 excess_bits 降序、其余字段升序确定性排列。

    Raises:
        ValueError: 序列长度超过 ``hyp.max_points``。
    """
    y = np.asarray(values.values, dtype=np.float64)
    m = y.size
    if m > hyp.max_points:
        raise ValueError("values 长度超过 max_points")
    min_rank = _GRADE_RANK[min_grade]
    min_block = (
        GRADE_B_MIN_N if min_rank >= _GRADE_RANK["B"] else _MIN_FIT_POINTS
    )
    if m < min_block:
        return []
    tol = tolerance(hyp.precision, float(np.ptp(y)))
    stream_length = hyp.max_offset + m
    n_offsets = hyp.max_offset + 1
    matches: list[ReplayMatch] = []
    for seed in hyp.seeds:
        stream = _generate_stream(
            hyp.generator, hyp.distribution, seed, stream_length
        )
        candidates = _screen_offsets(stream, y, tol, hyp.max_offset, min_block)
        for offset in candidates:
            window = stream[offset : offset + m]
            block = _refine_block(y, window, tol, min_block)
            if block is None:
                continue
            a, b, start, end, residuals = block
            n = end - start
            block_values = y[start:end]
            sd = float(np.std(block_values, ddof=1)) if n > 1 else 0.0
            if not math.isfinite(sd) or sd <= 0:
                continue
            p_value = single_value_pvalue(tol, sd)
            search_space = float(len(hyp.seeds)) * n_offsets * max(1, m - n + 1)
            bits = excess_bits(n, p_value, search_space)
            match_grade = grade(n, bits)
            if _GRADE_RANK[match_grade] < min_rank:
                continue
            matches.append(
                ReplayMatch(
                    seed=seed,
                    generator=hyp.generator,
                    distribution=hyp.distribution,
                    offset=offset,
                    a=a,
                    b=b,
                    n=n,
                    excess_bits=bits,
                    residuals=[float(r) for r in residuals],
                    grade=match_grade,
                )
            )
    matches.sort(
        key=lambda item: (
            -item.excess_bits,
            item.seed,
            item.generator,
            item.distribution,
            item.offset,
        )
    )
    return matches
