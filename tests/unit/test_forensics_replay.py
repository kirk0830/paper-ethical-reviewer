"""seed 重放核心算法（仿射拟合/块生长/评分）单元测试。"""

from __future__ import annotations

import csv
import importlib.util
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest

from paper_ethical_reviewer.forensics.replay import replay_sequence
from paper_ethical_reviewer.forensics.schema import (
    CandidateSequence,
    ReplayHypothesis,
)
from paper_ethical_reviewer.forensics.seeds import common_seeds


def _load_factory() -> ModuleType:
    """从 fixtures 目录加载合成样本工厂模块。

    Returns:
        已执行的 seed_replay_factory 模块。
    """
    path = (
        Path(__file__).resolve().parents[1]
        / "fixtures"
        / "seed_replay_factory.py"
    )
    spec = importlib.util.spec_from_file_location("seed_replay_factory", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载 seed_replay_factory")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_factory = _load_factory()


def _legacy_normal_hypothesis(
    precision: int = 2,
    max_offset: int = 1024,
) -> ReplayHypothesis:
    """构造 legacy + normal 的默认假设。

    Args:
        precision: 打印小数位。
        max_offset: 偏移搜索上限。

    Returns:
        使用常用种子集的假设对象。
    """
    return ReplayHypothesis(
        generator="legacy",
        distribution="normal",
        seeds=common_seeds(),
        precision=precision,
        max_offset=max_offset,
    )


def test_smoking_gun_seed42_detected_as_grade_a() -> None:
    """seed-42 legacy 正态 2 位小数样本被 A 级检出。"""
    values = _factory.legacy_normal(seed=42, n=30, decimals=2)
    matches = replay_sequence(
        CandidateSequence(values=values),
        _legacy_normal_hypothesis(precision=2),
    )
    assert len(matches) == 1
    match = matches[0]
    assert match.seed == 42
    assert match.generator == "legacy"
    assert match.distribution == "normal"
    assert match.offset == 0
    assert match.n >= 20
    assert match.grade == "A"
    assert match.excess_bits >= 30.0
    assert len(match.residuals) == match.n
    assert max(abs(r) for r in match.residuals) <= 0.015


def test_affine_invariance_recovers_transformed_values() -> None:
    """仿射缩放平移后仍命中同一 seed，拟合 a/b 接近真值。"""
    values = _factory.affine_legacy_normal(
        a=12.0,
        b=3.7,
        seed=42,
        n=30,
        decimals=2,
    )
    matches = replay_sequence(
        CandidateSequence(values=values),
        _legacy_normal_hypothesis(precision=2),
    )
    assert matches
    match = matches[0]
    assert match.seed == 42
    assert match.grade == "A"
    assert match.a == pytest.approx(12.0, abs=0.05)
    assert match.b == pytest.approx(3.7, abs=0.05)


def test_negative_control_produces_no_match() -> None:
    """与常用种子无关的随机数据不产生 B 级及以上匹配。"""
    values = _factory.unrelated_normal(seed=999_999, n=30, decimals=2)
    matches = replay_sequence(
        CandidateSequence(values=values),
        _legacy_normal_hypothesis(precision=2),
    )
    assert matches == []


def test_negative_control_pcg64_produces_no_match() -> None:
    """负对照在 pcg64 假设下同样不误报。"""
    values = _factory.unrelated_normal(seed=999_999, n=30, decimals=2)
    hyp = ReplayHypothesis(
        generator="pcg64",
        distribution="normal",
        seeds=common_seeds(),
        precision=2,
    )
    matches = replay_sequence(CandidateSequence(values=values), hyp)
    assert matches == []


def test_rounding_tolerance_detects_two_and_four_decimals() -> None:
    """2 位与 4 位小数样本均可检出，4 位样本富余 bits 更高。"""
    values_2 = _factory.legacy_normal(seed=42, n=30, decimals=2)
    values_4 = _factory.legacy_normal(seed=42, n=30, decimals=4)
    matches_2 = replay_sequence(
        CandidateSequence(values=values_2),
        _legacy_normal_hypothesis(precision=2),
    )
    matches_4 = replay_sequence(
        CandidateSequence(values=values_4),
        _legacy_normal_hypothesis(precision=4),
    )
    assert matches_2 and matches_4
    assert matches_2[0].seed == 42
    assert matches_4[0].seed == 42
    assert matches_2[0].grade == "A"
    assert matches_4[0].grade == "A"
    assert matches_4[0].excess_bits > matches_2[0].excess_bits


def test_pcg64_small_seed_detected() -> None:
    """default_rng(42) 正态样本命中 pcg64 生成器。"""
    values = _factory.pcg64_normal(seed=42, n=30, decimals=2)
    hyp = ReplayHypothesis(
        generator="pcg64",
        distribution="normal",
        seeds=common_seeds(),
        precision=2,
    )
    matches = replay_sequence(CandidateSequence(values=values), hyp)
    assert matches
    match = matches[0]
    assert match.seed == 42
    assert match.generator == "pcg64"
    assert match.distribution == "normal"
    assert match.n >= 20
    assert match.grade == "A"


def test_legacy_uniform_detected_at_off_zero() -> None:
    """Legacy 均匀分布样本在指定精度下可被检出。"""
    values = _factory.legacy_uniform(seed=1234, n=30, decimals=3)
    hyp = ReplayHypothesis(
        generator="legacy",
        distribution="uniform",
        seeds=common_seeds(),
        precision=3,
    )
    matches = replay_sequence(CandidateSequence(values=values), hyp)
    assert matches
    assert matches[0].seed == 1234
    assert matches[0].distribution == "uniform"
    assert matches[0].grade == "A"


def test_nonzero_stream_offset_and_odd_alignment_detected() -> None:
    """从流中非零偏移（含奇数起点）截取的片段可被定位。"""
    for start in (100, 1159):
        raw = np.random.RandomState(7).standard_normal(start + 30)
        values = [float(x) for x in np.round(raw[start : start + 30], 2)]
        hyp = _legacy_normal_hypothesis(precision=2, max_offset=1200)
        matches = replay_sequence(CandidateSequence(values=values), hyp)
        assert matches
        match = matches[0]
        assert match.seed == 7
        assert match.offset == start
        assert match.n == 30
        assert match.grade == "A"


def test_replay_from_fixture_csv_in_tmp_path(tmp_path: Path) -> None:
    """由工厂脚本写入 tmp_path 的 CSV 样本可被读取并检出。"""
    csv_path = tmp_path / "legacy_seed42.csv"
    values = _factory.legacy_normal(seed=42, n=30, decimals=2)
    _factory.write_csv(csv_path, values)
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        loaded = [float(row["value"]) for row in reader]
    matches = replay_sequence(
        CandidateSequence(
            values=loaded,
            document="fixture.csv",
            location="column value",
        ),
        _legacy_normal_hypothesis(precision=2),
    )
    assert matches and matches[0].seed == 42


def test_short_sequence_returns_empty() -> None:
    """长度不足 B 级最小块（8 点）时直接返回空列表。"""
    matches = replay_sequence(
        CandidateSequence(values=[0.1, 0.2, 0.3, 0.4]),
        ReplayHypothesis(
            generator="legacy",
            distribution="normal",
            seeds=[42],
            precision=2,
        ),
    )
    assert matches == []


def test_values_longer_than_max_points_rejected() -> None:
    """序列长度超过假设的 max_points 时抛出 ValueError。"""
    hyp = ReplayHypothesis(
        generator="legacy",
        distribution="normal",
        seeds=[42],
        precision=2,
        max_points=10,
    )
    with pytest.raises(ValueError):
        replay_sequence(
            CandidateSequence(values=[0.1] * 11),
            hyp,
        )
