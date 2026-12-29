"""PDF 文本抽取编排：按模式选择本地/云端后端，主备降级并读写缓存。

- ``local``：只用本地文本层抽取器，未提供本地抽取器时报错。
- ``always``：按 ``cloud_order`` 依次尝试云端后端，某后端抛任何异常
  时记录并尝试下一个；全部失败或链为空时报错。
- ``auto``：先跑本地抽取（质量合格即返回）；本地不合格或本地抽取失败
  时转到云端主备链，均失败则报错。本地不合格结果仍写入本地缓存，避免
  重复抽取。

缓存键为 ``(pdf_sha256, extractor.name, extractor.version)``；
``no_cache=True`` 时跳过读取缓存并强制重抽，重抽后仍写回缓存。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from paper_ethical_reviewer.extract.base import (
    ExtractionError,
    ExtractionResult,
    Extractor,
)
from paper_ethical_reviewer.extract.cache import ExtractCache

MODES = frozenset({"auto", "always", "local"})


@dataclass(frozen=True)
class ExtractOutcome:
    """一次文本抽取的结果与来源信息。

    Attributes:
        result: 抽取结果（含 Markdown、页数、后端与质量标记）。
        cache_hit: 是否直接命中缓存（未真正调用抽取器）。
        backend: 实际产出结果的后端名，恒等于 ``result.backend``。
    """

    result: ExtractionResult
    cache_hit: bool
    backend: str


def _extract_with_cache(
    extractor: Extractor,
    pdf_path: Path,
    sha256: str,
    cache: ExtractCache,
    no_cache: bool,
) -> tuple[ExtractionResult, bool]:
    """带缓存地调用单个抽取器。

    Args:
        extractor: 待调用的抽取器。
        pdf_path: 待抽取的 PDF 路径。
        sha256: PDF 内容 SHA-256 摘要。
        cache: 缓存实例。
        no_cache: 为 True 时跳过缓存读取。

    Returns:
        元组 ``(result, cache_hit)``。

    Raises:
        ExtractionError: 抽取器失败。
    """
    if not no_cache:
        cached = cache.get(sha256, extractor.name, extractor.version)
        if cached is not None:
            return cached, True
    result = extractor.extract(pdf_path)
    cache.put(sha256, extractor.name, extractor.version, result)
    return result, False


def _extract_from_cloud(
    pdf_path: Path,
    sha256: str,
    *,
    cache: ExtractCache,
    cloud_extractors: Mapping[str, Extractor] | None,
    cloud_order: Sequence[str],
    no_cache: bool,
) -> ExtractOutcome:
    """按主备顺序尝试云端抽取链。

    Args:
        pdf_path: 待抽取的 PDF 路径。
        sha256: PDF 内容 SHA-256 摘要。
        cache: 缓存实例。
        cloud_extractors: 后端名到抽取器的映射。
        cloud_order: 云端后端尝试顺序。
        no_cache: 为 True 时跳过缓存读取。

    Returns:
        首个成功后端的抽取结果。

    Raises:
        ExtractionError: 云端链为空或全部后端失败。
    """
    mapping = cloud_extractors or {}
    ordered = [(name, mapping[name]) for name in cloud_order if name in mapping]
    if not ordered:
        raise ExtractionError("云端 OCR 链为空（未配置可用的云端后端或凭据）")
    failures: list[str] = []
    for name, extractor in ordered:
        try:
            result, cache_hit = _extract_with_cache(
                extractor,
                pdf_path,
                sha256,
                cache,
                no_cache,
            )
        except Exception as exc:
            failures.append(f"{name}: {exc}")
            continue
        return ExtractOutcome(
            result=result,
            cache_hit=cache_hit,
            backend=result.backend,
        )
    raise ExtractionError("云端 OCR 全部失败: " + "; ".join(failures))


def extract_pdf(
    pdf_path: Path,
    sha256: str,
    *,
    mode: str,
    cache: ExtractCache,
    local: Extractor | None = None,
    cloud_extractors: Mapping[str, Extractor] | None = None,
    cloud_order: Sequence[str] = (),
    no_cache: bool = False,
) -> ExtractOutcome:
    """按模式抽取 PDF 文本并套用缓存。

    Args:
        pdf_path: 待抽取的 PDF 路径。
        sha256: PDF 内容 SHA-256 摘要，用作缓存键。
        mode: ``"auto"``、``"always"`` 或 ``"local"``。
        cache: 抽取结果缓存实例。
        local: 本地文本层抽取器；``auto`` 与 ``local`` 模式必填。
        cloud_extractors: 云端后端映射（键为后端名）。
        cloud_order: 云端主备尝试顺序，例如 ``("mineru", "paddleocr")``。
        no_cache: 为 True 时忽略缓存强制重抽。

    Returns:
        含结果、缓存命中标记与实际后端的 ``ExtractOutcome``。

    Raises:
        ValueError: ``mode`` 取值非法。
        ExtractionError: 所需抽取器缺失、本地文本层不合格且云端不可用，
            或云端后端全部失败。
    """
    if mode not in MODES:
        raise ValueError(f"未知抽取模式: {mode!r}")
    if mode == "always":
        return _extract_from_cloud(
            pdf_path,
            sha256,
            cache=cache,
            cloud_extractors=cloud_extractors,
            cloud_order=cloud_order,
            no_cache=no_cache,
        )
    if local is None:
        raise ExtractionError(f"{mode} 模式需要提供本地文本层抽取器")
    if mode == "local":
        result, cache_hit = _extract_with_cache(
            local,
            pdf_path,
            sha256,
            cache,
            no_cache,
        )
        return ExtractOutcome(
            result=result,
            cache_hit=cache_hit,
            backend=result.backend,
        )
    local_result: ExtractionResult | None = None
    local_cache_hit = False
    local_reason = ""
    try:
        local_result, local_cache_hit = _extract_with_cache(
            local,
            pdf_path,
            sha256,
            cache,
            no_cache,
        )
    except ExtractionError as exc:
        local_reason = f"本地抽取失败: {exc}"
    if local_result is not None and local_result.quality_ok:
        return ExtractOutcome(
            result=local_result,
            cache_hit=local_cache_hit,
            backend=local_result.backend,
        )
    try:
        return _extract_from_cloud(
            pdf_path,
            sha256,
            cache=cache,
            cloud_extractors=cloud_extractors,
            cloud_order=cloud_order,
            no_cache=no_cache,
        )
    except ExtractionError as exc:
        detail = local_reason or "本地文本层不合格"
        raise ExtractionError(
            f"{detail}，且无可用云端 OCR 结果/凭据: {exc}"
        ) from exc
