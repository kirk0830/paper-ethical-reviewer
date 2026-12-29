"""取证 schema 护栏与字段校验单元测试。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from paper_ethical_reviewer.forensics.schema import (
    MAX_OFFSET,
    MAX_POINTS,
    MAX_SEED,
    MAX_SEEDS,
    CandidateSequence,
    ReplayHypothesis,
    ReplayMatch,
)


def _base_hypothesis() -> dict[str, object]:
    """构造最小合法假设字典。

    Returns:
        可传入 ReplayHypothesis.model_validate 的字典。
    """
    return {
        "generator": "legacy",
        "distribution": "normal",
        "seeds": [42],
    }


def test_hypothesis_defaults() -> None:
    """缺省 precision/max_points/max_offset 使用合理默认值。"""
    hyp = ReplayHypothesis.model_validate(_base_hypothesis())
    assert hyp.precision == 2
    assert hyp.max_points == MAX_POINTS
    assert 0 < hyp.max_offset <= MAX_OFFSET


def test_hypothesis_dedupes_seeds_preserving_order() -> None:
    """重复种子被去除且保留首次出现顺序。"""
    payload = _base_hypothesis()
    payload["seeds"] = [42, 7, 42, 1234, 7]
    hyp = ReplayHypothesis.model_validate(payload)
    assert hyp.seeds == [42, 7, 1234]


@pytest.mark.parametrize(
    "bad_seed",
    [-1, MAX_SEED + 1, 2**33],
)
def test_hypothesis_rejects_seed_out_of_range(bad_seed: int) -> None:
    """负数或超过 2³²−1 的种子被拒绝。"""
    payload = _base_hypothesis()
    payload["seeds"] = [bad_seed]
    with pytest.raises(ValidationError):
        ReplayHypothesis.model_validate(payload)


def test_hypothesis_rejects_empty_seeds() -> None:
    """空种子列表被拒绝。"""
    payload = _base_hypothesis()
    payload["seeds"] = []
    with pytest.raises(ValidationError):
        ReplayHypothesis.model_validate(payload)


def test_hypothesis_rejects_too_many_seeds() -> None:
    """超过数量上限的种子列表被拒绝。"""
    payload = _base_hypothesis()
    payload["seeds"] = [0] * (MAX_SEEDS + 1)
    with pytest.raises(ValidationError):
        ReplayHypothesis.model_validate(payload)


def test_hypothesis_rejects_bad_generator_and_distribution() -> None:
    """非法生成器/分布族/未知字段被拒绝。"""
    payload = _base_hypothesis()
    payload["generator"] = "mt19937"
    with pytest.raises(ValidationError):
        ReplayHypothesis.model_validate(payload)
    payload = _base_hypothesis()
    payload["distribution"] = "poisson"
    with pytest.raises(ValidationError):
        ReplayHypothesis.model_validate(payload)
    payload = _base_hypothesis()
    payload["extra_field"] = 1
    with pytest.raises(ValidationError):
        ReplayHypothesis.model_validate(payload)


@pytest.mark.parametrize(
    "field,value",
    [
        ("precision", -1),
        ("precision", 18),
        ("max_points", 0),
        ("max_points", MAX_POINTS + 1),
        ("max_offset", -1),
        ("max_offset", MAX_OFFSET + 1),
    ],
)
def test_hypothesis_rejects_out_of_range_numbers(
    field: str,
    value: int,
) -> None:
    """精度/长度/偏移护栏越界被拒绝。"""
    payload = _base_hypothesis()
    payload[field] = value
    with pytest.raises(ValidationError):
        ReplayHypothesis.model_validate(payload)


def test_candidate_sequence_accepts_anchor_and_defaults() -> None:
    """候选序列可带可选锚点字段，缺省为空串。"""
    seq = CandidateSequence(values=[1.0, 2.0, 3.0])
    assert seq.document == ""
    assert seq.location == ""
    anchored = CandidateSequence(
        values=[1.0],
        document="main.pdf",
        location="p.3 Fig.2",
    )
    assert anchored.document == "main.pdf"


def test_candidate_sequence_rejects_empty_and_too_long() -> None:
    """空序列与超长序列被拒绝。"""
    with pytest.raises(ValidationError):
        CandidateSequence(values=[])
    with pytest.raises(ValidationError):
        CandidateSequence(values=[1.0] * (MAX_POINTS + 1))


@pytest.mark.parametrize("bad_value", [float("nan"), float("inf")])
def test_candidate_sequence_rejects_non_finite(bad_value: float) -> None:
    """含 NaN 或无穷大的数值序列被拒绝。"""
    with pytest.raises(ValidationError):
        CandidateSequence(values=[1.0, bad_value])


def test_candidate_sequence_rejects_extra_field() -> None:
    """候选序列拒绝未知字段。"""
    with pytest.raises(ValidationError):
        CandidateSequence(values=[1.0], unknown=1)


def _valid_match() -> dict[str, object]:
    """构造最小合法匹配字典。

    Returns:
        可传入 ReplayMatch.model_validate 的字典。
    """
    return {
        "seed": 42,
        "generator": "legacy",
        "distribution": "normal",
        "offset": 0,
        "a": 0.0,
        "b": 1.0,
        "n": 2,
        "excess_bits": 30.0,
        "residuals": [0.0, 0.0],
        "grade": "A",
    }


def test_replay_match_valid_and_residual_length_guard() -> None:
    """合法匹配可解析；残差数量与 n 不符时被拒绝。"""
    match = ReplayMatch.model_validate(_valid_match())
    assert match.grade == "A"
    bad = _valid_match()
    bad["residuals"] = [0.0]
    with pytest.raises(ValidationError):
        ReplayMatch.model_validate(bad)


def test_replay_match_rejects_bad_grade_and_extra() -> None:
    """非法分级与未知字段被拒绝。"""
    bad = _valid_match()
    bad["grade"] = "D"
    with pytest.raises(ValidationError):
        ReplayMatch.model_validate(bad)
    bad = _valid_match()
    bad["unexpected"] = True
    with pytest.raises(ValidationError):
        ReplayMatch.model_validate(bad)
