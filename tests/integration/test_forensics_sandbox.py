"""受约束子进程沙箱集成测试（真实拉起本包 worker）。"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from paper_ethical_reviewer.forensics import sandbox
from paper_ethical_reviewer.forensics.cache import ForensicsCache
from paper_ethical_reviewer.forensics.sandbox import (
    SandboxError,
    run_replay_sandboxed,
)
from paper_ethical_reviewer.forensics.schema import (
    CandidateSequence,
    ReplayHypothesis,
)
from paper_ethical_reviewer.forensics.seeds import common_seeds

pytestmark = pytest.mark.integration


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


def _legacy_normal_hypothesis() -> ReplayHypothesis:
    """构造 legacy + normal 的默认假设。

    Returns:
        使用常用种子集、2 位精度的假设对象。
    """
    return ReplayHypothesis(
        generator="legacy",
        distribution="normal",
        seeds=common_seeds(),
        precision=2,
        max_offset=1024,
    )


def _spawn_spy(
    monkeypatch: pytest.MonkeyPatch,
) -> list[subprocess.Popen[bytes]]:
    """监视 Popen 调用并记录创建的子进程。

    Args:
        monkeypatch: pytest 补丁工具。

    Returns:
        用于收集子进程实例的列表。
    """
    real_popen = subprocess.Popen
    created: list[subprocess.Popen[bytes]] = []

    def _spy(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
        """记录并转发到真实 Popen。"""
        proc = real_popen(*args, **kwargs)  # type: ignore[call-overload]
        created.append(proc)
        return proc

    monkeypatch.setattr(sandbox.subprocess, "Popen", _spy)
    return created


def test_evidence_seed42_detected_via_sandbox() -> None:
    """合成 seed-42 legacy normal 铁证经沙箱检出 A 级。"""
    values = CandidateSequence(
        values=_factory.legacy_normal(seed=42, n=30, decimals=2)
    )
    matches = run_replay_sandboxed(
        values,
        _legacy_normal_hypothesis(),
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


def test_negative_control_not_flagged_via_sandbox() -> None:
    """与常用种子无关的负对照经沙箱不误报。"""
    values = CandidateSequence(
        values=_factory.unrelated_normal(seed=999_999, n=30, decimals=2)
    )
    matches = run_replay_sandboxed(
        values,
        _legacy_normal_hypothesis(),
        timeout_s=120,
    )
    assert matches == []


def test_timeout_kills_worker_and_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """极小超时抛 SandboxError 且子进程已被终止。"""
    created = _spawn_spy(monkeypatch)
    values = CandidateSequence(
        values=_factory.legacy_normal(seed=42, n=30, decimals=2)
    )
    with pytest.raises(SandboxError):
        run_replay_sandboxed(
            values,
            _legacy_normal_hypothesis(),
            timeout_s=0.001,
        )
    assert created
    for proc in created:
        assert proc.poll() is not None


def test_cache_hit_skips_subprocess(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """同输入第二次调用命中缓存且不再拉起子进程。"""
    created = _spawn_spy(monkeypatch)
    cache = ForensicsCache(tmp_path / "cache")
    values = CandidateSequence(
        values=_factory.legacy_normal(seed=42, n=30, decimals=2)
    )
    hyp = _legacy_normal_hypothesis()
    first = run_replay_sandboxed(
        values,
        hyp,
        timeout_s=120,
        cache=cache,
    )
    assert len(created) == 1
    assert len(first) == 1
    assert first[0].seed == 42
    second = run_replay_sandboxed(
        values,
        hyp,
        timeout_s=120,
        cache=cache,
    )
    assert len(created) == 1
    assert [item.model_dump() for item in second] == [
        item.model_dump() for item in first
    ]


def test_invalid_schema_inputs_raise_sandbox_error() -> None:
    """超护栏数值/假设参数与非法 min_grade 抛 SandboxError。"""
    hyp = _legacy_normal_hypothesis()
    with pytest.raises(SandboxError):
        run_replay_sandboxed(
            {"values": [0.1] * 4097},
            hyp,
        )
    with pytest.raises(SandboxError):
        run_replay_sandboxed(
            CandidateSequence(values=_factory.legacy_normal(42, 30, 2)),
            {
                "generator": "legacy",
                "distribution": "normal",
                "seeds": [42],
                "max_offset": 2_000_000,
            },
        )
    with pytest.raises(SandboxError):
        run_replay_sandboxed(
            CandidateSequence(values=_factory.legacy_normal(42, 30, 2)),
            hyp,
            min_grade="Z",  # type: ignore[arg-type]
        )


def test_worker_rejects_malformed_json_and_missing_keys() -> None:
    """直接以非法 JSON / 缺键载荷调用 worker 时非零退出。"""
    command = [
        sys.executable,
        "-I",
        "-E",
        "-m",
        "paper_ethical_reviewer.forensics._worker",
    ]
    for payload in (b"{not-json", b"{}", b"[]"):
        result = subprocess.run(
            command,
            input=payload,
            capture_output=True,
            timeout=60,
            check=False,
        )
        assert result.returncode != 0
        assert result.stderr.strip()
        assert result.stdout == b""


def test_worker_schema_rejection_via_sandbox() -> None:
    """Worker 端 pydantic 拒绝非法字段时沙箱抛 SandboxError。"""
    command = [
        sys.executable,
        "-I",
        "-E",
        "-m",
        "paper_ethical_reviewer.forensics._worker",
    ]
    payload = json.dumps(
        {
            "values": {"values": [0.1, 0.2]},
            "hypothesis": {
                "generator": "bogus",
                "distribution": "normal",
                "seeds": [42],
            },
        }
    ).encode("utf-8")
    result = subprocess.run(
        command,
        input=payload,
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert result.returncode != 0
    assert result.stdout == b""


@pytest.mark.skipif(sys.platform != "win32", reason="仅 Windows Job Object")
def test_windows_job_object_probe() -> None:
    """Job Object 创建、三限额设置、进程赋值与父死子亡探针。"""
    job = sandbox._WindowsJob.create(30.0, 256 * 1024 * 1024)
    proc: subprocess.Popen[bytes] | None = None
    try:
        assert job.handle
        assert job.limit_flags & sandbox.JOB_OBJECT_LIMIT_ACTIVE_TIME
        assert job.limit_flags & sandbox.JOB_OBJECT_LIMIT_PROCESS_MEMORY
        assert job.limit_flags & sandbox.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        assert job.time_limit_100ns == 30 * 10_000_000
        assert job.memory_limit_bytes == 256 * 1024 * 1024
        proc = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-E",
                "-c",
                "import time; time.sleep(30)",
            ],
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        job.assign_process(
            proc.pid,
            getattr(proc, "_handle", None),
        )
    finally:
        job.close()
        if proc is not None:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=10)
    assert proc is not None
    assert proc.poll() is not None
