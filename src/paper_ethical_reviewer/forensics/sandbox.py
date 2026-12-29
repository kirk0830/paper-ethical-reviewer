"""受约束子进程沙箱：以 ``python -I -E`` 拉起固定审计 worker。

Windows 下为 worker 绑定 Job Object 资源限额（墙钟/用户态时间上限、
进程内存上限、父进程关闭句柄即杀子）；POSIX 下备用 ``resource``
的 ``RLIMIT_AS``/``RLIMIT_CPU``。外层以 ``communicate(timeout=)``
双保险，超时即杀子并抛 ``SandboxError``。可选接入 sha256 幂等缓存。
"""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from paper_ethical_reviewer.forensics.cache import ForensicsCache
from paper_ethical_reviewer.forensics.replay import ALGORITHM_VERSION
from paper_ethical_reviewer.forensics.schema import (
    CandidateSequence,
    ReplayGrade,
    ReplayHypothesis,
    ReplayMatch,
)

DEFAULT_TIMEOUT_S = 600.0
MAX_TIMEOUT_S = 600.0
_MIN_TIMEOUT_S = 0.001
DEFAULT_MEMORY_MB = 512
MIN_MEMORY_MB = 32
MAX_MEMORY_MB = 4096
_ALLOWED_GRADES = frozenset({"A", "B", "C"})
_WORKER_MODULE = "paper_ethical_reviewer.forensics._worker"

_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
_JOB_OBJECT_LIMIT_PROCESS_TIME = 0x00000002
_JOB_OBJECT_LIMIT_JOB_TIME = 0x00000004
# ADR 中的 LIMIT_ACTIVE_TIME 对应 Win32 JOB_OBJECT_LIMIT_JOB_TIME
# （作业累计时间上限，单位为 100 纳秒）。
JOB_OBJECT_LIMIT_ACTIVE_TIME = _JOB_OBJECT_LIMIT_JOB_TIME
JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_TERMINATE = 0x0001

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _JobObjectBasicLimitInformation(ctypes.Structure):
        """Win32 JOBOBJECT_BASIC_LIMIT_INFORMATION 结构。"""

        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _IoCounters(ctypes.Structure):
        """Win32 IO_COUNTERS 结构。"""

        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _JobObjectExtendedLimitInformation(ctypes.Structure):
        """Win32 JOBOBJECT_EXTENDED_LIMIT_INFORMATION 结构。"""

        _fields_ = [
            (
                "BasicLimitInformation",
                _JobObjectBasicLimitInformation,
            ),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateJobObjectW.argtypes = [
        wintypes.LPVOID,
        wintypes.LPCWSTR,
    ]
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
    ]
    _kernel32.SetInformationJobObject.restype = wintypes.BOOL
    _kernel32.AssignProcessToJobObject.argtypes = [
        wintypes.HANDLE,
        wintypes.HANDLE,
    ]
    _kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    _kernel32.OpenProcess.argtypes = [
        wintypes.DWORD,
        wintypes.BOOL,
        wintypes.DWORD,
    ]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL


class SandboxError(RuntimeError):
    """沙箱子进程超时、资源超限、失败或输出非法。"""


class _WindowsJob:
    """Windows Job Object 资源限额封装（仅 win32 可用）。"""

    def __init__(
        self,
        handle: int,
        limit_flags: int,
        time_limit_100ns: int,
        memory_limit_bytes: int,
    ) -> None:
        """保存已创建的作业句柄与限额参数。

        Args:
            handle: ``CreateJobObjectW`` 返回的作业句柄。
            limit_flags: 传入的 ``LimitFlags`` 位掩码。
            time_limit_100ns: 时间上限（100 纳秒单位）。
            memory_limit_bytes: 进程内存上限（字节）。
        """
        self.handle = handle
        self.limit_flags = limit_flags
        self.time_limit_100ns = time_limit_100ns
        self.memory_limit_bytes = memory_limit_bytes

    @classmethod
    def create(cls, timeout_s: float, memory_limit_bytes: int) -> _WindowsJob:
        """创建作业并设置时间/内存/父死子亡限额。

        Args:
            timeout_s: 时间上限（秒），换算为 100 纳秒单位。
            memory_limit_bytes: 单进程内存上限（字节）。

        Returns:
            已配置限额的作业对象。

        Raises:
            SandboxError: 创建或设置限额失败。
        """
        handle = _kernel32.CreateJobObjectW(None, None)
        if not handle:
            raise SandboxError("CreateJobObjectW 失败")
        time_limit = max(1, int(timeout_s * 10_000_000))
        flags = (
            JOB_OBJECT_LIMIT_ACTIVE_TIME
            | _JOB_OBJECT_LIMIT_PROCESS_TIME
            | JOB_OBJECT_LIMIT_PROCESS_MEMORY
            | JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        )
        info = _JobObjectExtendedLimitInformation()
        info.BasicLimitInformation.LimitFlags = flags
        info.BasicLimitInformation.PerJobUserTimeLimit = time_limit
        info.BasicLimitInformation.PerProcessUserTimeLimit = time_limit
        info.ProcessMemoryLimit = memory_limit_bytes
        ok = _kernel32.SetInformationJobObject(
            handle,
            _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            _kernel32.CloseHandle(handle)
            raise SandboxError("SetInformationJobObject 失败")
        return cls(handle, flags, time_limit, memory_limit_bytes)

    def assign_process(self, pid: int, handle: int | None = None) -> None:
        """将子进程加入作业。

        Args:
            pid: 子进程 PID（``handle`` 缺省时用 ``OpenProcess`` 打开）。
            handle: 可选的已有进程句柄（借用，不负责关闭）。

        Raises:
            SandboxError: 打开进程或分配作业失败。
        """
        owned = False
        process_handle = handle
        if not process_handle:
            process_handle = _kernel32.OpenProcess(
                _PROCESS_SET_QUOTA | _PROCESS_TERMINATE,
                False,
                pid,
            )
            owned = True
        if not process_handle:
            raise SandboxError("OpenProcess 失败")
        try:
            if not _kernel32.AssignProcessToJobObject(
                self.handle,
                process_handle,
            ):
                raise SandboxError("AssignProcessToJobObject 失败")
        finally:
            if owned:
                _kernel32.CloseHandle(process_handle)

    def close(self) -> None:
        """关闭作业句柄（触发 KILL_ON_JOB_CLOSE，终止残留子进程）。"""
        if self.handle:
            _kernel32.CloseHandle(self.handle)
            self.handle = 0


def _clamp_timeout(timeout_s: float) -> float:
    """校验并钳制超时秒数至 ``[0.001, 600]``。

    Args:
        timeout_s: 调用方请求的超时秒数。

    Returns:
        钳制后的超时秒数。

    Raises:
        SandboxError: 参数非数值、非有限或非正。
    """
    if isinstance(timeout_s, bool) or not isinstance(
        timeout_s,
        (int, float),
    ):
        raise SandboxError("timeout_s 必须为数值")
    value = float(timeout_s)
    if not math.isfinite(value) or value <= 0:
        raise SandboxError("timeout_s 必须为正有限数值")
    return min(max(value, _MIN_TIMEOUT_S), MAX_TIMEOUT_S)


def _clamp_memory_mb(memory_limit_mb: int) -> int:
    """校验并钳制内存上限（MB）至 ``[32, 4096]``。

    Args:
        memory_limit_mb: 调用方请求的内存上限（MB）。

    Returns:
        钳制后的内存上限（MB）。

    Raises:
        SandboxError: 参数非整数或非正。
    """
    if isinstance(memory_limit_mb, bool) or not isinstance(
        memory_limit_mb,
        int,
    ):
        raise SandboxError("memory_limit_mb 必须为整数")
    if memory_limit_mb <= 0:
        raise SandboxError("memory_limit_mb 必须为正整数")
    return min(max(memory_limit_mb, MIN_MEMORY_MB), MAX_MEMORY_MB)


def _make_posix_preexec(
    timeout_s: float,
    memory_limit_bytes: int,
) -> Callable[[], None]:
    """构造 POSIX 子进程资源限额回调。

    Args:
        timeout_s: CPU 时间上限（秒）。
        memory_limit_bytes: 虚拟内存上限（字节）。

    Returns:
        供 ``subprocess.Popen(preexec_fn=...)`` 使用的无参回调。
    """
    import resource

    cpu_seconds = max(1, math.ceil(timeout_s))

    def _apply_limits() -> None:
        """在子进程 exec 前设置 RLIMIT_AS 与 RLIMIT_CPU。"""
        resource.setrlimit(
            resource.RLIMIT_AS,
            (memory_limit_bytes, memory_limit_bytes),
        )
        resource.setrlimit(
            resource.RLIMIT_CPU,
            (cpu_seconds, cpu_seconds),
        )

    return _apply_limits


def _terminate(proc: subprocess.Popen[bytes]) -> None:
    """终止子进程并回收，忽略已退出或等待超时。

    Args:
        proc: 子进程句柄。
    """
    if proc.poll() is None:
        proc.kill()
    try:
        proc.wait(timeout=5)
    except (subprocess.TimeoutExpired, OSError):
        pass


def _summarize_stderr(stderr: bytes) -> str:
    """将子进程 stderr 解码为单行简短摘要。

    Args:
        stderr: 子进程标准错误字节。

    Returns:
        截断至 200 字符的单行摘要。
    """
    text = stderr.decode("utf-8", errors="replace")
    line = " ".join(text.split())
    return line[:200]


def compute_cache_key(
    values: CandidateSequence,
    hyp: ReplayHypothesis,
    min_grade: ReplayGrade = "B",
) -> str:
    """计算包含算法版本的规范化输入 sha256 缓存键。

    Args:
        values: 候选数值序列。
        hyp: 重放假设。
        min_grade: 最低分级。

    Returns:
        64 位小写十六进制 sha256 摘要。
    """
    canonical = json.dumps(
        {
            "algorithm_version": ALGORITHM_VERSION,
            "values": values.model_dump(),
            "hypothesis": hyp.model_dump(),
            "min_grade": min_grade,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def run_replay_sandboxed(
    values: CandidateSequence | dict[str, Any],
    hyp: ReplayHypothesis | dict[str, Any],
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    memory_limit_mb: int = DEFAULT_MEMORY_MB,
    cache: ForensicsCache | None = None,
    min_grade: ReplayGrade = "B",
) -> list[ReplayMatch]:
    """在受约束子进程中执行 seed 重放搜索。

    输入经 pydantic 校验后序列化为 JSON 交给固定 worker；子进程在
    Windows 下绑定 Job Object 限额，在 POSIX 下使用 ``resource``。
    超时、非零退出、输出非合法 JSON 或 schema 不符均抛 ``SandboxError``。

    Args:
        values: 候选数值序列（模型或可校验字典）。
        hyp: 重放假设（模型或可校验字典）。
        timeout_s: 墙钟超时秒数（钳制至 0.001–600）。
        memory_limit_mb: 单进程内存上限 MB（钳制至 32–4096）。
        cache: 可选 ``ForensicsCache``；命中时不拉起子进程。
        min_grade: 返回匹配的最低分级（A/B/C，默认 B）。

    Returns:
        达标匹配列表（按富余 bits 降序）。

    Raises:
        SandboxError: 输入非法、子进程超时/失败/内存超限或输出非法。
    """
    clamped_timeout = _clamp_timeout(timeout_s)
    memory_bytes = _clamp_memory_mb(memory_limit_mb) * 1024 * 1024
    if min_grade not in _ALLOWED_GRADES:
        raise SandboxError("min_grade 必须为 A/B/C")
    try:
        values_model = (
            values
            if isinstance(values, CandidateSequence)
            else CandidateSequence.model_validate(values)
        )
        hyp_model = (
            hyp
            if isinstance(hyp, ReplayHypothesis)
            else ReplayHypothesis.model_validate(hyp)
        )
    except ValidationError as exc:
        raise SandboxError(
            f"输入未通过 schema 校验: {exc.error_count()} 项错误"
        ) from exc
    key = compute_cache_key(values_model, hyp_model, min_grade)
    if cache is not None:
        cached = cache.get(key, ALGORITHM_VERSION)
        if cached is not None:
            return cached
    payload = {
        "values": values_model.model_dump(),
        "hypothesis": hyp_model.model_dump(),
        "min_grade": min_grade,
    }
    json_bytes = json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    command = [sys.executable, "-I", "-E", "-m", _WORKER_MODULE]
    creationflags = (
        subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    )
    preexec: Callable[[], None] | None = None
    if sys.platform != "win32":
        preexec = _make_posix_preexec(clamped_timeout, memory_bytes)
    try:
        proc: subprocess.Popen[bytes] = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=creationflags,
            preexec_fn=preexec,
        )
    except OSError as exc:
        raise SandboxError("无法拉起 worker 子进程") from exc
    job: _WindowsJob | None = None
    try:
        if sys.platform == "win32":
            job = _WindowsJob.create(clamped_timeout, memory_bytes)
            borrowed = getattr(proc, "_handle", None)
            job.assign_process(proc.pid, int(borrowed) if borrowed else None)
        stdout, stderr = proc.communicate(
            input=json_bytes,
            timeout=clamped_timeout,
        )
    except subprocess.TimeoutExpired as exc:
        _terminate(proc)
        raise SandboxError(f"worker 超时（>{clamped_timeout:g}s）") from exc
    except SandboxError:
        _terminate(proc)
        raise
    finally:
        if job is not None:
            job.close()
        if proc.poll() is None:
            _terminate(proc)
    if proc.returncode != 0:
        summary = _summarize_stderr(stderr)
        raise SandboxError(
            f"worker 失败（退出码 {proc.returncode}）: {summary}"
        )
    try:
        raw: object = json.loads(stdout.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SandboxError("worker 输出不是合法 JSON") from exc
    if not isinstance(raw, list):
        raise SandboxError("worker 输出必须为 JSON 数组")
    try:
        matches = [ReplayMatch.model_validate(item) for item in raw]
    except ValidationError as exc:
        raise SandboxError("worker 输出未通过 ReplayMatch 校验") from exc
    if cache is not None:
        cache.put(key, ALGORITHM_VERSION, matches)
    return matches
