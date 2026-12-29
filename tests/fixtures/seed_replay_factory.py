"""合成 seed 重放取证测试样本的可复现工厂。

所有样本均由固定种子确定性生成，不依赖真实论文数据。可直接作为
脚本运行，将样例 CSV 写入指定目录（默认当前目录）：

``pixi run python tests/fixtures/seed_replay_factory.py --out-dir scratch``
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import numpy as np

# 负对照专用种子：有意置于 common_seeds() 之外。
NEGATIVE_SEED = 999_999


def legacy_normal(
    seed: int = 42,
    n: int = 30,
    decimals: int | None = 2,
) -> list[float]:
    """生成 numpy legacy 标准正态样本。

    Args:
        seed: RandomState 种子。
        n: 样本点数。
        decimals: 保留小数位；None 表示不舍入。

    Returns:
        样本数值列表。
    """
    raw = np.random.RandomState(seed).standard_normal(n)
    return _round_list(raw, decimals)


def pcg64_normal(
    seed: int = 42,
    n: int = 30,
    decimals: int | None = 2,
) -> list[float]:
    """生成 numpy default_rng（PCG64）标准正态样本。

    Args:
        seed: default_rng 种子。
        n: 样本点数。
        decimals: 保留小数位；None 表示不舍入。

    Returns:
        样本数值列表。
    """
    raw = np.random.default_rng(seed).standard_normal(n)
    return _round_list(raw, decimals)


def legacy_uniform(
    seed: int = 1234,
    n: int = 30,
    decimals: int | None = 3,
) -> list[float]:
    """生成 numpy legacy 均匀分布样本。

    Args:
        seed: RandomState 种子。
        n: 样本点数。
        decimals: 保留小数位；None 表示不舍入。

    Returns:
        样本数值列表。
    """
    raw = np.random.RandomState(seed).random_sample(n)
    return _round_list(raw, decimals)


def affine_legacy_normal(
    a: float = 12.0,
    b: float = 3.7,
    seed: int = 42,
    n: int = 30,
    decimals: int | None = 2,
) -> list[float]:
    """生成 affine 变换后的 legacy 正态样本（value = a + b·z）。

    Args:
        a: 仿射截距。
        b: 仿射斜率。
        seed: RandomState 种子。
        n: 样本点数。
        decimals: 保留小数位；None 表示不舍入。

    Returns:
        变换后的样本数值列表。
    """
    raw = b * np.random.RandomState(seed).standard_normal(n) + a
    return _round_list(raw, decimals)


def unrelated_normal(
    seed: int = NEGATIVE_SEED,
    n: int = 30,
    decimals: int | None = 2,
) -> list[float]:
    """生成负对照样本：种子故意不在常用种子集内。

    Args:
        seed: 负对照种子。
        n: 样本点数。
        decimals: 保留小数位；None 表示不舍入。

    Returns:
        与常用种子流无关的样本数值列表。
    """
    raw = np.random.RandomState(seed).standard_normal(n)
    return _round_list(raw, decimals)


def write_csv(path: Path, values: list[float]) -> None:
    """将数值序列逐行写入 CSV 文件。

    Args:
        path: 目标 CSV 路径。
        values: 待写入数值列表。
    """
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["value"])
        for value in values:
            writer.writerow([repr(float(value))])


def _round_list(
    raw: np.ndarray,
    decimals: int | None,
) -> list[float]:
    """按指定小数位舍入数组并转为 Python 浮点列表。

    Args:
        raw: 原始数组。
        decimals: 小数位；None 表示不舍入。

    Returns:
        舍入后的 Python 浮点列表。
    """
    if decimals is None:
        return [float(x) for x in raw]
    return [float(x) for x in np.round(raw, decimals)]


def main(argv: list[str] | None = None) -> int:
    """命令行入口：输出确定性合成样本 CSV。

    Args:
        argv: 命令行参数（默认取 sys.argv[1:]）。

    Returns:
        进程退出码（0 表示成功）。
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    samples = {
        "legacy_seed42_normal_2dp.csv": legacy_normal(42, 30, 2),
        "legacy_seed42_normal_4dp.csv": legacy_normal(42, 30, 4),
        "legacy_seed42_affine_2dp.csv": affine_legacy_normal(
            12.0, 3.7, 42, 30, 2
        ),
        "pcg64_seed42_normal_2dp.csv": pcg64_normal(42, 30, 2),
        "legacy_seed1234_uniform_3dp.csv": legacy_uniform(1234, 30, 3),
        "negative_seed999999_normal_2dp.csv": unrelated_normal(
            NEGATIVE_SEED, 30, 2
        ),
    }
    for name, values in samples.items():
        write_csv(out_dir / name, values)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
