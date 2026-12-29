"""固定审计 worker：经 stdin 接收 JSON 假设，经 stdout 输出 JSON 匹配。

由沙箱以 ``python -I -E -m paper_ethical_reviewer.forensics._worker``
拉起。仅依赖标准库 ``json``/``sys``、``numpy``（经 forensics 间接加载）
与本包 ``forensics`` 模块；不做网络访问、不写文件、不读取凭据。
"""

from __future__ import annotations

import json
import sys

import numpy as np  # noqa: F401  # 显式加载以固定 worker 依赖面

from paper_ethical_reviewer.forensics.replay import replay_sequence
from paper_ethical_reviewer.forensics.schema import (
    CandidateSequence,
    ReplayHypothesis,
)

_ALLOWED_GRADES = frozenset({"A", "B", "C"})


def _short_error(exc: BaseException) -> str:
    """生成不含路径细节的简短错误摘要。

    Args:
        exc: 捕获的异常。

    Returns:
        单行错误摘要（截断至 160 字符）。
    """
    message = str(exc).replace("\r", " ").replace("\n", " ").strip()
    summary = f"{type(exc).__name__}: {message}"
    return summary[:160]


def run_payload(payload: object) -> list[dict[str, object]]:
    """校验输入载荷并执行一次 seed 重放，返回可 JSON 序列化的匹配列表。

    Args:
        payload: 解析后的 JSON 对象，须含 ``values``（候选序列字段）、
            ``hypothesis``（假设字段）与可选的 ``min_grade``（默认 ``B``）。

    Returns:
        ``ReplayMatch`` 的字典列表。

    Raises:
        TypeError: 载荷不是对象或缺少必需键。
        ValueError: 输入字段不符合 schema、``min_grade`` 非法或序列
            长度超限。
    """
    if not isinstance(payload, dict):
        raise TypeError("payload 必须为 JSON 对象")
    if "values" not in payload or "hypothesis" not in payload:
        raise KeyError("payload 缺少 values 或 hypothesis")
    values = CandidateSequence.model_validate(payload["values"])
    hyp = ReplayHypothesis.model_validate(payload["hypothesis"])
    min_grade = payload.get("min_grade", "B")
    if not isinstance(min_grade, str) or min_grade not in _ALLOWED_GRADES:
        raise ValueError("min_grade 必须为 A/B/C")
    matches = replay_sequence(
        values,
        hyp,
        min_grade=min_grade,
    )
    return [match.model_dump() for match in matches]


def main() -> int:
    """Worker 入口：从 stdin 读 JSON，向 stdout 写 JSON。

    Returns:
        进程退出码（0 表示成功，1 表示任何错误）。
    """
    try:
        raw = sys.stdin.buffer.read().decode("utf-8")
        payload = json.loads(raw)
        matches = run_payload(payload)
        text = json.dumps(matches, ensure_ascii=False)
        sys.stdout.buffer.write(text.encode("utf-8"))
        sys.stdout.buffer.flush()
    except Exception as exc:
        sys.stderr.write(_short_error(exc) + "\n")
        sys.stderr.flush()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
