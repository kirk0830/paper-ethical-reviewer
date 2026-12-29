"""seed 重放取证的假设、候选数值序列与匹配结果 schema。"""

from __future__ import annotations

import math
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

GeneratorName = Literal["legacy", "pcg64"]
DistributionName = Literal["uniform", "normal"]
ReplayGrade = Literal["A", "B", "C"]

MAX_SEED = 2**32 - 1
MAX_SEEDS = 1_000_000
MAX_POINTS = 4096
MAX_OFFSET = 1_000_000
DEFAULT_PRECISION = 2
DEFAULT_MAX_OFFSET = 1024

SeedInt = Annotated[int, Field(ge=0, le=MAX_SEED)]


def _require_finite(value: float, name: str) -> float:
    """校验浮点数为有限值。

    Args:
        value: 待校验数值。
        name: 字段名，用于错误信息。

    Returns:
        原样返回的数值。

    Raises:
        ValueError: 数值为 NaN 或无穷大。
    """
    if not math.isfinite(value):
        raise ValueError(f"{name} 必须为有限数值")
    return value


class ReplayHypothesis(BaseModel):
    """一次 seed 重放搜索的假设参数。

    Attributes:
        generator: 随机数生成器族（legacy 为 ``RandomState``，pcg64 为
            ``default_rng``）。
        distribution: 抽样分布族（uniform 或 normal）。
        seeds: 待枚举种子列表（0 至 2³²−1，自动去重保序）。
        precision: 论文数值的打印小数位。
        max_points: 允许的候选序列长度上限。
        max_offset: 流内偏移搜索上限（含端点）。
    """

    model_config = ConfigDict(extra="forbid")

    generator: GeneratorName
    distribution: DistributionName
    seeds: Annotated[list[SeedInt], Field(min_length=1, max_length=MAX_SEEDS)]
    precision: int = Field(default=DEFAULT_PRECISION, ge=0, le=17)
    max_points: int = Field(default=MAX_POINTS, ge=1, le=MAX_POINTS)
    max_offset: int = Field(default=DEFAULT_MAX_OFFSET, ge=0, le=MAX_OFFSET)

    @field_validator("seeds")
    @classmethod
    def _dedupe_seeds(cls, value: list[int]) -> list[int]:
        """去除重复种子并保留首次出现的顺序。

        Args:
            value: 原始种子列表。

        Returns:
            去重后的种子列表。
        """
        return list(dict.fromkeys(value))


class CandidateSequence(BaseModel):
    """从论文中提取的待比对数值序列及可选锚点。

    Attributes:
        values: 按绘制或行序排列的数值序列。
        document: 文档标识（供上层集成使用）。
        location: 数值位置描述（供上层集成使用）。
    """

    model_config = ConfigDict(extra="forbid")

    values: Annotated[list[float], Field(min_length=1, max_length=MAX_POINTS)]
    document: str = ""
    location: str = ""

    @field_validator("values")
    @classmethod
    def _check_values(cls, value: list[float]) -> list[float]:
        """校验序列中的每个数值均为有限值。

        Args:
            value: 原始数值列表。

        Returns:
            校验通过的数值列表。

        Raises:
            ValueError: 序列含 NaN 或无穷大。
        """
        for item in value:
            _require_finite(item, "values")
        return value


class ReplayMatch(BaseModel):
    """一条达到分级阈值的 seed 重放匹配结果。

    Attributes:
        seed: 命中的种子。
        generator: 随机数生成器族。
        distribution: 抽样分布族。
        offset: 匹配块在生成流内的起始偏移（含抽样）。
        a: 仿射拟合截距（value ≈ a + b·z）。
        b: 仿射拟合斜率。
        n: 匹配块长度（点数）。
        excess_bits: 扣除搜索空间后的富余证据量（bits）。
        residuals: 匹配块逐点残差（value − (a + b·z)）。
        grade: 证据分级（A/B/C）。
    """

    model_config = ConfigDict(extra="forbid")

    seed: SeedInt
    generator: GeneratorName
    distribution: DistributionName
    offset: int = Field(ge=0)
    a: float
    b: float
    n: int = Field(ge=1)
    excess_bits: float
    residuals: list[float]
    grade: ReplayGrade

    @field_validator("a", "b")
    @classmethod
    def _check_params(cls, value: float) -> float:
        """校验仿射参数为有限值。

        Args:
            value: 待校验的仿射参数。

        Returns:
            原样返回的参数。

        Raises:
            ValueError: 参数为 NaN 或无穷大。
        """
        return _require_finite(value, "affine parameter")

    @field_validator("residuals")
    @classmethod
    def _check_residuals(cls, value: list[float]) -> list[float]:
        """校验残差均为有限值。

        Args:
            value: 原始残差列表。

        Returns:
            校验通过的残差列表。

        Raises:
            ValueError: 残差含 NaN 或无穷大。
        """
        for item in value:
            _require_finite(item, "residuals")
        return value

    @model_validator(mode="after")
    def _check_residual_length(self) -> ReplayMatch:
        """校验残差数量与匹配块长度一致。

        Returns:
            校验通过的模型自身。

        Raises:
            ValueError: 残差数量不等于 n。
        """
        if len(self.residuals) != self.n:
            raise ValueError("residuals 长度必须等于 n")
        return self


class TranscribedSequence(BaseModel):
    """视觉模型对单张光栅页的数值序列转录结果。

    Attributes:
        values: 按绘制顺序转录的数值序列（长度上限沿用 ``MAX_POINTS``）。
        precision: 对打印小数位数的估计（0 至 17 的有限数值）。
        region: 转录区域的文字描述（图中位置/系列）。
        axis_hint: 坐标轴或系列提示；无法确定时为 None。
    """

    model_config = ConfigDict(extra="forbid")

    values: Annotated[list[float], Field(min_length=1, max_length=MAX_POINTS)]
    precision: float = Field(ge=0, le=17)
    region: str = Field(max_length=200)
    axis_hint: str | None = Field(default=None, max_length=200)

    @field_validator("values")
    @classmethod
    def _check_values(cls, value: list[float]) -> list[float]:
        """校验序列中的每个数值均为有限值。

        Args:
            value: 原始数值列表。

        Returns:
            校验通过的数值列表。

        Raises:
            ValueError: 序列含 NaN 或无穷大。
        """
        for item in value:
            _require_finite(item, "values")
        return value

    @field_validator("precision")
    @classmethod
    def _check_precision(cls, value: float) -> float:
        """校验精度估计为有限数值。

        Args:
            value: 原始精度估计。

        Returns:
            原样返回的精度估计。

        Raises:
            ValueError: 精度为 NaN 或无穷大。
        """
        return _require_finite(value, "precision")
