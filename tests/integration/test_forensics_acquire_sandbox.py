"""SI 直读 → 受约束沙箱重放端到端集成测试。"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from paper_ethical_reviewer.forensics.acquire import acquire_data_file
from paper_ethical_reviewer.forensics.sandbox import run_replay_sandboxed
from paper_ethical_reviewer.forensics.schema import ReplayHypothesis
from paper_ethical_reviewer.forensics.seeds import common_seeds

pytestmark = pytest.mark.integration


def _load_factory() -> ModuleType:
    """从 fixtures 目录加载合成 SI 数据工厂模块。

    Returns:
        已执行的 si_data_factory 模块。
    """
    path = (
        Path(__file__).resolve().parents[1] / "fixtures" / "si_data_factory.py"
    )
    spec = importlib.util.spec_from_file_location("si_data_factory", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载 si_data_factory")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_factory = _load_factory()


def test_xlsx_acquire_then_sandbox_replay_grade_a(
    tmp_path: Path,
) -> None:
    """合成 seed-42 xlsx 直读后经沙箱重放命中 A 级。"""
    path = tmp_path / "seed42.xlsx"
    values = _factory.seed42_normal(30, 2)
    rows = [["value"], *[[value] for value in values]]
    _factory.write_xlsx(path, {"Sheet1": rows})
    acquired = acquire_data_file(path).sequences
    assert len(acquired) == 1
    hyp = ReplayHypothesis(
        generator="legacy",
        distribution="normal",
        seeds=common_seeds(),
        precision=acquired[0].precision,
        max_offset=1024,
    )
    matches = run_replay_sandboxed(
        acquired[0].sequence,
        hyp,
        timeout_s=120,
    )
    assert len(matches) == 1
    match = matches[0]
    assert match.seed == 42
    assert match.generator == "legacy"
    assert match.distribution == "normal"
    assert match.grade == "A"
    assert match.n >= 20
    assert match.excess_bits >= 30.0
