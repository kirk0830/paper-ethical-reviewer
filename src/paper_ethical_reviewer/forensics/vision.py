"""取证视觉兜底通道：光栅页判定、VLM 转录、k=3 投票与跨通道比对。

光栅页指含图像 XObject 但文本表/矢量通道未取到数值序列的页。转录经
pydantic 严格 schema（``TranscribedSequence``，extra=forbid）校验，
同页独立调用 k=3 次后逐索引投票（容差内至少 2/3 一致才保留该点）；
同页存在文本表/矢量序列时经 ``agree_sequences`` 对表，仅一致值计证据。
纯光栅无对照序列封顶 B 级（由 stage 统一封顶）。
"""

from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_raw

from paper_ethical_reviewer import credentials
from paper_ethical_reviewer.config import AppConfig
from paper_ethical_reviewer.env_overrides import (
    ENV_FORENSICS_VISION_BASE_URL,
    ENV_FORENSICS_VISION_MODEL,
    ENV_LLM_BASE_URL,
    ENV_LLM_MODEL,
    llm_api_key_from_env,
)
from paper_ethical_reviewer.forensics.acquire import AcquiredSequence
from paper_ethical_reviewer.forensics.pdf_acquire import agree_sequences
from paper_ethical_reviewer.forensics.schema import (
    CandidateSequence,
    ReplayGrade,
    TranscribedSequence,
)
from paper_ethical_reviewer.llm.client import LlmClient, LlmError
from paper_ethical_reviewer.render import PageImage, image_data_url

VOTE_CALLS = 3
_MAAS_URL_ENV = "PARATERA_MAAS_URL"
_MAX_PRECISION = 17
_FENCE_RE = re.compile(
    r"^```(?:json)?\s*(.*?)\s*```$",
    re.DOTALL | re.IGNORECASE,
)
TRANSCRIPTION_PROMPT = (
    "你是科学图表数值转录助手。请读取图中散点/柱/曲线（或表格）的"
    "数值，按绘制顺序（从左到右、从上到下）逐点转录为数值序列。\n"
    "只输出一个 JSON 对象，不得输出 JSON 以外的任何文字，不得使用 "
    "Markdown 代码块围栏。JSON 结构必须严格为：\n"
    '{"values": [数值, ...], "precision": 小数位数, '
    '"region": "图中区域描述", "axis_hint": "坐标轴/系列描述或 null"}\n'
    "要求：1. values 按绘制顺序排列，每个元素为数字；"
    "2. precision 为数值打印小数位数的保守估计（0 至 17）；"
    "3. region 描述转录的图/区域位置；"
    "4. axis_hint 写坐标轴或系列提示，无法确定时给 null；"
    "5. 不得编造图中不存在的数值，看不清的点请省略。"
)


class RasterPageError(ValueError):
    """PDF 无法打开或光栅页检测失败。"""


class VisionDisabledError(ValueError):
    """视觉端点未配置（base_url/model/密钥缺失）。"""


@dataclass(frozen=True)
class VisionEndpoint:
    """解析后的视觉端点配置（密钥不在配置文件中）。

    Attributes:
        base_url: OpenAI 兼容服务基地址。
        model: 视觉模型名。
        api_key: Bearer 凭据（调用时使用，不得写入日志或文件）。
    """

    base_url: str
    model: str
    api_key: str

    def build_client(self, cfg: AppConfig) -> LlmClient:
        """按端点构造 ``LlmClient``。

        Args:
            cfg: 应用配置（取 llm.timeout_s/max_retries）。

        Returns:
            构造好的客户端。
        """
        return LlmClient(
            self.base_url,
            self.api_key,
            self.model,
            timeout_s=cfg.llm.timeout_s,
            max_retries=cfg.llm.max_retries,
        )


@dataclass(frozen=True)
class RasterPage:
    """一个待转录的光栅候选页。

    Attributes:
        document_path: PDF 文件路径。
        page_no: 1 起页码。
    """

    document_path: Path
    page_no: int


@dataclass(frozen=True)
class VoteResult:
    """k=3 逐索引投票结果。

    Attributes:
        values: 保留的一致数值（按索引顺序）。
        dropped: 被丢弃的索引数。
        total: 参与投票的索引总数（各次转录最大长度）。
        precision: 投票采用的整数小数位估计。
    """

    values: tuple[float, ...]
    dropped: int
    total: int
    precision: int

    @property
    def partial_ratio(self) -> float:
        """返回丢弃点占比（0 至 1）。

        Returns:
            丢弃数除以总索引数；总数为 0 时返回 0。
        """
        if self.total <= 0:
            return 0.0
        return self.dropped / self.total


@dataclass(frozen=True)
class CrossCheckResult:
    """光栅序列与同图其他通道序列的交叉校验结果。

    Attributes:
        status: ``agree``/``partial``/``mismatch``/``no_counterpart``。
        values: 可计证据的数值（纯光栅时为投票序列；不一致时为空）。
        grade_cap: 一致/部分一致封顶 B；不一致封顶 C；纯光栅封顶 B。
    """

    status: str
    values: tuple[float, ...]
    grade_cap: ReplayGrade


def _clean_env_value(env: Mapping[str, str], name: str) -> str:
    """读取环境变量并去空白。

    Args:
        env: 环境变量映射。
        name: 环境变量名。

    Returns:
        去空白后的非空值；缺失或空白时返回空串。
    """
    return env.get(name, "").strip()


def resolve_vision_endpoint(
    cfg: AppConfig,
    *,
    env: Mapping[str, str] | None = None,
    secret_loader: Callable[[str], str | None] | None = None,
) -> VisionEndpoint | None:
    """解析视觉端点：``forensics.vision`` 优先，回退主 LLM 端点/模型。

    回退链（逐字段）：
    1. ``cfg.forensics.vision.*``（已含会话 env 覆盖）；
    2. 环境变量 ``PAPER_REVIEW_FORENSICS_VISION_*``；
    3. ``cfg.llm.*`` 与 ``PAPER_REVIEW_LLM_*``；base_url 另回退
       ``PARATERA_MAAS_URL``。
    密钥沿用主 LLM 凭据链：``PAPER_REVIEW_LLM_API_KEY`` 优先，其次
    凭据管理器 ``llm.api_key``（其自身回退 ``OPENAI_API_KEY`` 等）。

    Args:
        cfg: 应用配置。
        env: 环境变量映射；None 时读取 ``os.environ``。
        secret_loader: 密钥读取函数（默认 ``credentials.get_secret``）；
            测试可注入假函数。

    Returns:
        端点齐全时返回 ``VisionEndpoint``；base_url/model/密钥任一缺失
        时返回 None（调用方按通道禁用处理）。
    """
    source = os.environ if env is None else env
    vision_cfg = cfg.forensics.vision
    base_url = (
        vision_cfg.base_url.strip()
        or _clean_env_value(source, ENV_FORENSICS_VISION_BASE_URL)
        or cfg.llm.base_url.strip()
        or _clean_env_value(source, ENV_LLM_BASE_URL)
        or _clean_env_value(source, _MAAS_URL_ENV)
    )
    model = (
        vision_cfg.model.strip()
        or _clean_env_value(source, ENV_FORENSICS_VISION_MODEL)
        or cfg.llm.model.strip()
        or _clean_env_value(source, ENV_LLM_MODEL)
    )
    api_key = llm_api_key_from_env(source)
    if not api_key:
        loader = (
            secret_loader
            if secret_loader is not None
            else credentials.get_secret
        )
        try:
            secret = loader("llm.api_key")
        except Exception:
            secret = None
        api_key = (secret or "").strip() if isinstance(secret, str) else ""
    if not base_url or not model or not api_key:
        return None
    return VisionEndpoint(
        base_url=base_url,
        model=model,
        api_key=api_key,
    )


def vision_disabled_limitation() -> str:
    """返回视觉端点未配置时的引导 limitation 文案。

    Returns:
        中文引导说明（禁用通道但不报错）。
    """
    return (
        "数值取证：视觉端点未配置或不可用（forensics.vision 与主 LLM "
        "端点均缺少 base_url/model/密钥），光栅图兜底转录通道已禁用，"
        "未执行光栅取数；如需光栅取数，请用 config set "
        "forensics.vision.base_url 与 forensics.vision.model 配置支持视觉"
        "的 OpenAI 兼容端点（密钥沿用 llm.api_key）。"
    )


def find_image_pages(pdf_path: Path) -> list[int]:
    """返回 PDF 中含图像 XObject 的页码（1 起）。

    Args:
        pdf_path: PDF 文件路径。

    Returns:
        含至少一个图像对象的页码升序列表。

    Raises:
        RasterPageError: 文件不存在、无法打开或页面枚举失败。
    """
    target = Path(pdf_path)
    if not target.is_file():
        raise RasterPageError(f"PDF 文件不存在: {target.name}")
    try:
        document = pdfium.PdfDocument(str(target))
    except Exception as exc:
        raise RasterPageError(
            f"无法打开 PDF 文件 {target.name}: {exc}"
        ) from exc
    try:
        pages: list[int] = []
        for page_index in range(len(document)):
            page = document.get_page(page_index)
            try:
                has_image = any(
                    obj.type == pdfium_raw.FPDF_PAGEOBJ_IMAGE
                    for obj in page.get_objects()
                )
            finally:
                page.close()
            if has_image:
                pages.append(page_index + 1)
        return pages
    except Exception as exc:
        raise RasterPageError(
            f"检测 PDF 光栅页失败 {target.name}: {exc}"
        ) from exc
    finally:
        document.close()


def transcription_messages(image: PageImage, *, page_no: int) -> list[dict]:
    """构造单页 VLM 转录消息（文本提示 + 页面图像）。

    Args:
        image: 渲染后的页面图像。
        page_no: 页码（1 起），写入提示文本便于定位。

    Returns:
        OpenAI 兼容消息列表。
    """
    text = (
        f"{TRANSCRIPTION_PROMPT}\n\n"
        f"当前为第 {page_no} 页渲染图（DPI={image.dpi}）。"
    )
    return [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": text},
                {
                    "type": "image_url",
                    "image_url": {"url": image_data_url(image.png_bytes)},
                },
            ],
        }
    ]


def parse_transcription(content: str) -> TranscribedSequence:
    """把 VLM 返回文本解析并校验为 ``TranscribedSequence``。

    允许去除 Markdown 代码块围栏；非法 JSON、缺字段、额外字段或非
    有限数值均抛出 ``ValueError``（含 pydantic 校验错误）。

    Args:
        content: VLM 返回的 content 文本。

    Returns:
        校验通过的转录序列。

    Raises:
        ValueError: 内容为空、非合法 JSON 或不符合 schema。
    """
    text = content.strip()
    if not text:
        raise ValueError("转录内容为空")
    fenced = _FENCE_RE.match(text)
    if fenced is not None:
        text = fenced.group(1).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"转录内容不是合法 JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("转录内容不是 JSON 对象")
    return TranscribedSequence.model_validate(data)


def transcribe_page(
    client: LlmClient,
    image: PageImage,
    *,
    page_no: int,
    calls: int = VOTE_CALLS,
) -> tuple[list[TranscribedSequence], list[str]]:
    """对单页独立调用 VLM ``calls`` 次并校验每次转录结果。

    Args:
        client: LLM 客户端（测试注入 mock HTTP transport）。
        image: 页面渲染图像。
        page_no: 页码（1 起）。
        calls: 独立调用次数（默认 3）。

    Returns:
        元组 ``(有效转录列表, 失败原因列表)``。
    """
    messages = transcription_messages(image, page_no=page_no)
    valid: list[TranscribedSequence] = []
    errors: list[str] = []
    for call_index in range(calls):
        try:
            response = client.chat(messages, response_format_json=True)
            valid.append(parse_transcription(response.content))
        except (LlmError, ValueError) as exc:
            errors.append(f"第 {call_index + 1} 次转录失败: {exc}")
    return valid, errors


def vote_transcriptions(
    items: Sequence[TranscribedSequence],
    *,
    calls: int = VOTE_CALLS,
    tol: float | None = None,
) -> VoteResult:
    """对同一页多次独立转录逐索引投票。

    每个索引收集各次转录中存在的数值；容差内至少 ``2/3``（即 ≥2 次
    独立调用）一致的簇才保留该点，取簇内均值；否则丢弃该点并计入
    partial 比例。不同长度的转录按索引对齐，缺失视为不一致。

    Args:
        items: 至少 2 份有效转录。
        calls: 独立调用总次数（默认 3）；保留阈值按 ``2/3`` 计算。
        tol: 逐点一致容差；None 时按最小小数位估计取
            ``0.5×10⁻precision``（下限 1e-9）。

    Returns:
        含保留数值、丢弃数、总索引数与精度的 ``VoteResult``。

    Raises:
        ValueError: 有效转录少于 2 份或 ``tol`` 非正/非有限。
    """
    if len(items) < 2:
        raise ValueError("至少需要 2 份有效转录才能投票")
    precision = int(round(min(item.precision for item in items)))
    precision = min(max(precision, 0), _MAX_PRECISION)
    if tol is None:
        tol = max(1e-9, 0.5 * 10.0 ** (-precision))
    if not math.isfinite(tol) or tol <= 0:
        raise ValueError("tol 必须为正有限数值")
    required = max(2, math.ceil(calls * 2 / 3))
    total = max(len(item.values) for item in items)
    kept: list[float] = []
    dropped = 0
    for index in range(total):
        values = [
            item.values[index] for item in items if index < len(item.values)
        ]
        cluster = _largest_cluster(values, tol)
        if len(cluster) >= required:
            kept.append(sum(cluster) / len(cluster))
        else:
            dropped += 1
    return VoteResult(
        values=tuple(kept),
        dropped=dropped,
        total=total,
        precision=precision,
    )


def _largest_cluster(values: Sequence[float], tol: float) -> list[float]:
    """在给定数值中寻找容差内互相一致的最大簇。

    Args:
        values: 候选数值列表。
        tol: 簇内最大最小差容差。

    Returns:
        最大簇的数值列表（簇大小并列时取极差更小者）；无 ≥2 簇时
        返回空列表。
    """
    if len(values) < 2:
        return []
    ordered = sorted(values)
    best: list[float] = []
    best_span = math.inf
    for start in range(len(ordered)):
        for end in range(start + 1, len(ordered)):
            span = ordered[end] - ordered[start]
            if span > tol:
                break
            size = end - start + 1
            if size > len(best) or (size == len(best) and span < best_span):
                best = ordered[start : end + 1]
                best_span = span
    return best


def _wrap_sequence(
    values: Sequence[float],
    precision: int,
) -> AcquiredSequence:
    """把裸数值序列包装为 ``AcquiredSequence`` 供 ``agree_sequences`` 用。

    Args:
        values: 数值序列。
        precision: 打印小数位。

    Returns:
        位置键统一为 ``("", "", "1")`` 的包装条目。
    """
    sequence = CandidateSequence(
        values=list(values),
        document="",
        location="column=1;precision=" + str(precision),
    )
    return AcquiredSequence(
        sequence=sequence,
        precision=precision,
        column_ref="1",
    )


def cross_check_sequence(
    values: Sequence[float],
    precision: int,
    counterparts: Sequence[tuple[Sequence[float], int]],
    *,
    tol: float | None = None,
) -> CrossCheckResult:
    """把光栅转录序列与同图其他通道序列经 ``agree_sequences`` 对表。

    仅逐点一致值计证据；存在一致/部分一致对照时封顶 B 级，全部不一致
    封顶 C 级；无任何对照序列（纯光栅）时保留投票序列并封顶 B 级。

    Args:
        values: 光栅投票后的数值序列。
        precision: 光栅转录小数位。
        counterparts: 同页其他通道的 ``(数值序列, 精度)`` 列表。
        tol: 比对绝对容差；None 时按最小精度取
            ``0.5×10⁻precision``（下限 1e-9）。

    Returns:
        ``CrossCheckResult``。
    """
    raster_values = list(values)
    if not counterparts:
        return CrossCheckResult(
            status="no_counterpart",
            values=tuple(raster_values),
            grade_cap="B",
        )
    raster_wrap = _wrap_sequence(raster_values, precision)
    fallback = CrossCheckResult(
        status="mismatch",
        values=(),
        grade_cap="C",
    )
    for other_values, other_precision in counterparts:
        if tol is None:
            min_precision = min(precision, other_precision)
            min_precision = min(max(min_precision, 0), _MAX_PRECISION)
            pair_tol = max(1e-9, 0.5 * 10.0 ** (-min_precision))
        else:
            pair_tol = tol
        other_wrap = _wrap_sequence(other_values, other_precision)
        agreement = agree_sequences(
            [other_wrap],
            [raster_wrap],
            tol=pair_tol,
        )
        if not agreement.items:
            continue
        item = agreement.items[0]
        if item.status in ("agree", "partial") and item.agreed_values:
            return CrossCheckResult(
                status=item.status,
                values=item.agreed_values,
                grade_cap=item.grade_cap,
            )
        if item.status == "mismatch":
            continue
    return fallback
