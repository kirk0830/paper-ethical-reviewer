"""沙箱辅助逻辑与 worker 导入面单元测试。"""

from __future__ import annotations

import ast
import math
from pathlib import Path

import pytest

from paper_ethical_reviewer.forensics import sandbox
from paper_ethical_reviewer.forensics.schema import (
    CandidateSequence,
    ReplayHypothesis,
)

_ALLOWED_WORKER_ROOTS = frozenset(
    {"__future__", "json", "sys", "numpy", "paper_ethical_reviewer"}
)


def _sample_values() -> CandidateSequence:
    """构造最小候选序列样本。

    Returns:
        含 3 个数值的候选序列。
    """
    return CandidateSequence(values=[0.5, -0.2, 1.1])


def _sample_hyp() -> ReplayHypothesis:
    """构造最小假设样本。

    Returns:
        单种子、短偏移的假设对象。
    """
    return ReplayHypothesis(
        generator="legacy",
        distribution="normal",
        seeds=[42, 42],
        precision=2,
        max_offset=16,
    )


def test_cache_key_is_deterministic_and_normalized() -> None:
    """缓存键稳定、对种子去重归一化且随 min_grade 变化。"""
    first = sandbox.compute_cache_key(_sample_values(), _sample_hyp(), "B")
    second = sandbox.compute_cache_key(_sample_values(), _sample_hyp(), "B")
    assert first == second
    assert len(first) == 64
    assert first != sandbox.compute_cache_key(
        _sample_values(),
        _sample_hyp(),
        "A",
    )
    deduped = ReplayHypothesis(
        generator="legacy",
        distribution="normal",
        seeds=[42],
        precision=2,
        max_offset=16,
    )
    assert first == sandbox.compute_cache_key(
        _sample_values(),
        deduped,
        "B",
    )


def test_timeout_clamping_and_validation() -> None:
    """超时上限/下限钳制，非正或非有限值拒绝。"""
    assert sandbox._clamp_timeout(600.0) == 600.0
    assert sandbox._clamp_timeout(1e9) == sandbox.MAX_TIMEOUT_S
    assert sandbox._clamp_timeout(0.001) == 0.001
    assert sandbox._clamp_timeout(1e-9) == sandbox._MIN_TIMEOUT_S
    for bad in (0.0, -1.0, math.nan, math.inf, True):
        with pytest.raises(sandbox.SandboxError):
            sandbox._clamp_timeout(bad)


def test_memory_clamping_and_validation() -> None:
    """内存上限钳制至 [32, 4096] MB，非法值拒绝。"""
    assert sandbox._clamp_memory_mb(512) == 512
    assert sandbox._clamp_memory_mb(1) == sandbox.MIN_MEMORY_MB
    assert sandbox._clamp_memory_mb(99999) == sandbox.MAX_MEMORY_MB
    for bad in (0, -64, True, 512.0):
        with pytest.raises(sandbox.SandboxError):
            sandbox._clamp_memory_mb(bad)  # type: ignore[arg-type]


def test_worker_import_surface_is_minimal() -> None:
    """Worker 仅导入标准库 json/sys、numpy 与本包 forensics。"""
    path = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "paper_ethical_reviewer"
        / "forensics"
        / "_worker.py"
    )
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    assert roots <= _ALLOWED_WORKER_ROOTS
    assert "httpx" not in source
    assert "socket" not in source
    assert "open(" not in source
    assert "pathlib" not in source
