"""单篇与批量审查编排：抽取、LLM 审查、报告写出、事件与取消。"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from paper_ethical_reviewer.config import (
    AppConfig,
    ConfigError,
    effective_cache_root,
)
from paper_ethical_reviewer.credentials import CredentialError, get_secret
from paper_ethical_reviewer.discover import (
    PaperSpec,
    discover_papers,
)
from paper_ethical_reviewer.env_overrides import (
    llm_api_key_from_env,
    ocr_mineru_token_from_env,
    ocr_paddleocr_api_key_from_env,
    ocr_paddleocr_model_from_env,
    ocr_paddleocr_url_from_env,
)
from paper_ethical_reviewer.events import EventEmitter
from paper_ethical_reviewer.extract.base import ExtractionError, Extractor
from paper_ethical_reviewer.extract.cache import ExtractCache
from paper_ethical_reviewer.extract.local import LocalTextExtractor
from paper_ethical_reviewer.extract.mineru_api import MinerUApiExtractor
from paper_ethical_reviewer.extract.paddleocr_api import PaddleOcrApiExtractor
from paper_ethical_reviewer.extract.service import extract_pdf
from paper_ethical_reviewer.forensics.cache import ForensicsCache
from paper_ethical_reviewer.forensics.stage import run_forensics_stage
from paper_ethical_reviewer.llm import (
    LlmClient,
    LlmError,
    PaperDocument,
    ReviewEngine,
    ReviewResult,
    prompt_sha256,
)
from paper_ethical_reviewer.render import (
    PageImage,
    RenderCache,
    RenderError,
    render_pdf_pages,
)
from paper_ethical_reviewer.report import write_report


class RunCancelled(Exception):  # noqa: N818
    """运行被用户取消。"""


@dataclass(frozen=True)
class PaperOutcome:
    """单篇论文的处理结果。

    Attributes:
        paper_id: 论文标识。
        status: ``"ok"`` 或 ``"failed"``。
        report_dir: 成功时的报告目录，失败时为 None。
        error: 失败时的错误描述，成功时为 None。
    """

    paper_id: str
    status: str
    report_dir: Path | None
    error: str | None


@dataclass(frozen=True)
class RunSummary:
    """一次批量运行的结果汇总。

    Attributes:
        outcomes: 按输入顺序排列的各篇结果元组。
    """

    outcomes: tuple[PaperOutcome, ...]

    @property
    def ok_count(self) -> int:
        """返回成功篇数。

        Returns:
            状态为 ``"ok"`` 的篇数。
        """
        return sum(1 for item in self.outcomes if item.status == "ok")

    @property
    def failed_count(self) -> int:
        """返回失败篇数。

        Returns:
            状态不为 ``"ok"`` 的篇数。
        """
        return sum(1 for item in self.outcomes if item.status != "ok")


def _emit(emit: EventEmitter | None, event: str, **fields: Any) -> None:
    """在发射器存在时输出一条事件。

    Args:
        emit: 事件发射器或 None。
        event: 事件名。
        **fields: 事件附加字段。
    """
    if emit is not None:
        emit.emit(event, **fields)


def _check_cancel(cancel_event: threading.Event | None) -> None:
    """在取消事件已置位时抛出 RunCancelled。

    Args:
        cancel_event: 取消事件或 None。

    Raises:
        RunCancelled: 取消事件已置位。
    """
    if cancel_event is not None and cancel_event.is_set():
        raise RunCancelled()


def _safe_secret(name: str) -> str | None:
    """读取密钥，失败或为空时返回 None。

    Args:
        name: 密钥名。

    Returns:
        去除首尾空白后的密钥；不可用时为 None。
    """
    try:
        value = get_secret(name)
    except CredentialError:
        return None
    if value is None:
        return None
    stripped = value.strip()
    return stripped if stripped else None


def build_llm_client(
    cfg: AppConfig,
    *,
    api_key_override: str | None = None,
) -> LlmClient:
    """按配置与密钥构造 LLM 客户端。

    Args:
        cfg: 应用配置。
        api_key_override: 命令行传入的密钥覆盖值；None 时依次读取
            ``PAPER_REVIEW_LLM_API_KEY`` 与凭据管理器。

    Returns:
        构造好的 LlmClient。

    Raises:
        ConfigError: base_url/model 为空，或 LLM 密钥缺失/读取失败。
    """
    base_url = cfg.llm.base_url.strip()
    if not base_url:
        base_url = os.environ.get("PARATERA_MAAS_URL", "").strip()
    model = cfg.llm.model.strip()
    if not base_url:
        raise ConfigError(
            "未配置 llm.base_url，请用 config set 设置，"
            "或设置环境变量 PARATERA_MAAS_URL。"
        )
    if not model:
        raise ConfigError("未配置 llm.model，请用 config set 设置。")
    if api_key_override is not None:
        api_key = api_key_override.strip()
    else:
        env_key = llm_api_key_from_env()
        if env_key is not None:
            api_key = env_key
        else:
            try:
                secret = get_secret("llm.api_key")
            except CredentialError as exc:
                raise ConfigError(str(exc)) from exc
            api_key = (secret or "").strip()
    if not api_key:
        raise ConfigError(
            "未配置 LLM 密钥，请用 config set-key llm.api_key 设置，"
            "或设置环境变量 PAPER_REVIEW_LLM_API_KEY"
            "（或 OPENAI_API_KEY、PARATERA_QIAO_API）。"
        )
    return LlmClient(
        base_url,
        api_key,
        model,
        reasoning_effort=cfg.llm.reasoning_effort,
        timeout_s=cfg.llm.timeout_s,
        max_retries=cfg.llm.max_retries,
    )


def build_cloud_extractors(cfg: AppConfig) -> dict[str, Extractor]:
    """按可用凭据构造云端 OCR 抽取器映射。

    凭据与 PaddleOCR 地址/模型优先读取会话环境变量覆盖
    （``PAPER_REVIEW_OCR_*``），缺失时回退到凭据管理器与服务商环境变量。

    Args:
        cfg: 应用配置（当前未使用，保留扩展位置）。

    Returns:
        后端名到抽取器的映射；缺少凭据的后端不创建。
    """
    extractors: dict[str, Extractor] = {}
    mineru_token = ocr_mineru_token_from_env() or _safe_secret(
        "ocr.mineru.token"
    )
    if mineru_token:
        extractors["mineru"] = MinerUApiExtractor(mineru_token)
    paddle_key = ocr_paddleocr_api_key_from_env() or _safe_secret(
        "ocr.paddleocr.api_key"
    )
    if paddle_key:
        extractors["paddleocr"] = PaddleOcrApiExtractor(
            paddle_key,
            job_url=ocr_paddleocr_url_from_env(),
            model=ocr_paddleocr_model_from_env(),
        )
    return extractors


def cloud_order(cfg: AppConfig) -> list[str]:
    """计算云端 OCR 主备尝试顺序。

    Args:
        cfg: 应用配置。

    Returns:
        主后端在前、降级后端非空且不同时追加在后。
    """
    order = [cfg.ocr.cloud_provider]
    fallback = cfg.ocr.fallback_provider
    if fallback and fallback != cfg.ocr.cloud_provider:
        order.append(fallback)
    return order


def _run_forensics(
    paper: PaperSpec,
    *,
    cfg: AppConfig,
    output_dir: Path,
    cache: ExtractCache,
    forensics_cache: ForensicsCache | None,
    markdown_by_file: Mapping[str, str],
    backend_by_file: Mapping[str, str],
    no_cache: bool,
    review_result: ReviewResult,
    run_meta: dict[str, Any],
    emit: EventEmitter | None,
    cancel_event: threading.Event | None,
) -> None:
    """在 LLM 审查后执行可选取证 stage 并合并结果（默认关闭不调用）。

    主抽取走云端 OCR 的文档额外取本地文本层 Markdown 供双通道对表；
    本地抽取失败时按单通道处理。取证 issues/limitations 原地合并进
    审查结果，统计与复现包目录写入 run_meta。

    Args:
        paper: 论文规格。
        cfg: 应用配置。
        output_dir: 报告根目录。
        cache: 抽取结果缓存。
        forensics_cache: 取证重放结果缓存或 None。
        markdown_by_file: 文件名到主抽取 Markdown 的映射。
        backend_by_file: 文件名到实际抽取后端名的映射。
        no_cache: 为 True 时忽略抽取缓存。
        review_result: LLM 审查结构化结果（原地合并）。
        run_meta: 运行元信息（原地写入 forensics 字段）。
        emit: 事件发射器或 None。
        cancel_event: 取消事件或 None。

    Raises:
        RunCancelled: 取消事件已置位。
    """
    _emit(emit, "forensics_started", paper_id=paper.paper_id)
    local_markdown_by_file: dict[str, str] = {}
    for doc in paper.documents:
        filename = doc.path.name
        if backend_by_file.get(filename) == "pypdfium2":
            continue
        try:
            local_outcome = extract_pdf(
                doc.path,
                doc.sha256,
                mode="local",
                cache=cache,
                local=LocalTextExtractor(),
                no_cache=no_cache,
            )
        except ExtractionError:
            continue
        local_markdown_by_file[filename] = local_outcome.result.markdown
    outcome = run_forensics_stage(
        paper,
        markdown_by_file=markdown_by_file,
        cfg=cfg,
        cache=forensics_cache,
        local_markdown_by_file=local_markdown_by_file,
        report_dir=output_dir / paper.paper_id,
        emit=emit,
        cancel_event=cancel_event,
    )
    review_result.issues.extend(outcome.issues)
    review_result.limitations.extend(outcome.limitations)
    run_meta["forensics"] = {
        "candidates": outcome.candidate_count,
        "matches": outcome.match_count,
        "disclosed": outcome.disclosed_count,
        "raster_candidates": outcome.raster_candidate_count,
        "raster_transcribed": outcome.raster_transcribed_count,
        "report_subdir": (
            str(outcome.report_subdir)
            if outcome.report_subdir is not None
            else None
        ),
    }
    _emit(
        emit,
        "forensics_finished",
        paper_id=paper.paper_id,
        candidates=outcome.candidate_count,
        matches=outcome.match_count,
        disclosed=outcome.disclosed_count,
        raster_candidates=outcome.raster_candidate_count,
        raster_transcribed=outcome.raster_transcribed_count,
    )


_VISION_REJECTION_STATUSES = frozenset({400, 413})
_VISION_MESSAGE_STATUSES = frozenset({415, 422})
_VISION_IMAGE_HINTS = (
    "image",
    "vision",
    "multimodal",
    "图像",
    "视觉",
    "图片",
)
_VISION_UNSUPPORTED_HINTS = (
    "not support",
    "unsupported",
    "does not support",
    "不支持",
    "invalid image",
    "image_url",
    "image or video",
)


def is_vision_rejection(error: Exception) -> bool:
    """判断 LLM 错误是否属于可回退的端点拒图（400/413/模型不支持）。

    状态码 400/413 直接视为拒图；其他 4xx 或网络错误仅在错误消息同时
    包含图像相关词与不支持/无效特征时视为拒图，避免把认证或限流错误
    误判为拒图。

    Args:
        error: LLM 调用抛出的异常。

    Returns:
        属于可回退的拒图错误时返回 True。
    """
    status = getattr(error, "status_code", None)
    if status in _VISION_REJECTION_STATUSES:
        return True
    if status is not None and status not in _VISION_MESSAGE_STATUSES:
        return False
    message = str(error).lower()
    if not any(hint in message for hint in _VISION_IMAGE_HINTS):
        return False
    return any(hint in message for hint in _VISION_UNSUPPORTED_HINTS)


def _vision_fallback_limitation(error: Exception) -> str:
    """生成自动回退纯文本时写入 limitations 的说明。

    Args:
        error: 触发回退的拒图异常（消息已由客户端脱敏）。

    Returns:
        记录回退原因的中文说明。
    """
    status = getattr(error, "status_code", None)
    detail = " ".join(str(error).split())[:160]
    prefix = f"HTTP {status}" if status is not None else "无状态码"
    return (
        f"LLM 端点拒绝图像输入（{prefix}：{detail}），"
        "已自动回退为纯文本审查，图像视觉核查未执行。"
    )


def _load_page_images(
    pdf_path: Path,
    pdf_sha256: str,
    *,
    dpi: int,
    render_cache: RenderCache,
    no_cache: bool,
) -> tuple[tuple[PageImage, ...], bool]:
    """渲染或读取缓存的全部页面图像。

    Args:
        pdf_path: PDF 路径。
        pdf_sha256: PDF 内容 sha256。
        dpi: 渲染 DPI。
        render_cache: 渲染缓存。
        no_cache: 为 True 时跳过缓存读取。

    Returns:
        元组 ``(页面图像元组, 是否命中缓存)``。

    Raises:
        RenderError: PDF 无法打开或渲染失败。
    """
    if not no_cache:
        cached = render_cache.get(pdf_sha256, dpi=dpi)
        if cached is not None:
            return cached, True
    images = render_pdf_pages(pdf_path, dpi=dpi)
    render_cache.put(pdf_sha256, images=images)
    return images, False


def review_paper(
    paper: PaperSpec,
    *,
    cfg: AppConfig,
    prompt: str,
    output_dir: Path,
    cache: ExtractCache,
    llm_client: LlmClient,
    cloud_extractors: Mapping[str, Extractor],
    no_cache: bool = False,
    ocr_mode: str | None = None,
    emit: EventEmitter | None = None,
    cancel_event: threading.Event | None = None,
    forensics_cache: ForensicsCache | None = None,
    render_cache: RenderCache | None = None,
    vision_enabled: bool | None = None,
) -> PaperOutcome:
    """审查单篇论文：抽取各文档、渲染页图、调用 LLM、可选取证、写出报告。

    Args:
        paper: 论文规格。
        cfg: 应用配置。
        prompt: 审查标准文本。
        output_dir: 报告根目录。
        cache: 抽取结果缓存。
        llm_client: LLM 客户端。
        cloud_extractors: 云端 OCR 抽取器映射。
        no_cache: 为 True 时忽略抽取缓存。
        ocr_mode: 抽取模式覆盖；None 时使用配置值。
        emit: 事件发射器或 None。
        cancel_event: 取消事件或 None。
        forensics_cache: 取证重放结果缓存；None 时取证不使用缓存。
        render_cache: 渲染 PNG 缓存；None 时使用配置的缓存根目录。
        vision_enabled: 视觉开关覆盖；None 时使用配置值。

    Returns:
        成功的 PaperOutcome。

    Raises:
        RunCancelled: 取消事件已置位。
        ExtractionError: 文档文本抽取失败。
        Exception: LLM 调用、解析或报告写出的异常原样抛出。
    """
    _check_cancel(cancel_event)
    mode = ocr_mode if ocr_mode is not None else cfg.ocr.mode
    use_vision = (
        vision_enabled if vision_enabled is not None else cfg.vision.enabled
    )
    if render_cache is None:
        render_cache = RenderCache(effective_cache_root(cfg))
    order = cloud_order(cfg)
    _emit(
        emit,
        "paper_started",
        paper_id=paper.paper_id,
        files=[doc.path.name for doc in paper.documents],
    )
    documents: list[PaperDocument] = []
    extraction_meta: list[dict[str, Any]] = []
    vision_render_meta: list[dict[str, Any]] = []
    vision_warnings: list[str] = []
    markdown_by_file: dict[str, str] = {}
    backend_by_file: dict[str, str] = {}
    for doc in paper.documents:
        _check_cancel(cancel_event)
        filename = doc.path.name
        _emit(emit, "extract_started", file=filename, role=doc.role)
        outcome = extract_pdf(
            doc.path,
            doc.sha256,
            mode=mode,
            cache=cache,
            local=LocalTextExtractor(),
            cloud_extractors=cloud_extractors,
            cloud_order=order,
            no_cache=no_cache,
        )
        result = outcome.result
        extraction_meta.append(
            {
                "file": filename,
                "backend": outcome.backend,
                "cache_hit": outcome.cache_hit,
                "pages": result.pages,
                "quality_ok": result.quality_ok,
            }
        )
        _emit(
            emit,
            "extract_finished",
            file=filename,
            backend=outcome.backend,
            cache_hit=outcome.cache_hit,
            pages=result.pages,
            quality_ok=result.quality_ok,
        )
        images: tuple[PageImage, ...] = ()
        if use_vision:
            try:
                rendered, render_hit = _load_page_images(
                    doc.path,
                    doc.sha256,
                    dpi=cfg.vision.dpi,
                    render_cache=render_cache,
                    no_cache=no_cache,
                )
            except (RenderError, OSError) as exc:
                vision_warnings.append(
                    f"页面渲染失败，已降级为纯文本：{filename}：{exc}"
                )
                vision_render_meta.append(
                    {
                        "file": filename,
                        "cache_hit": False,
                        "pages": result.pages,
                        "images": 0,
                        "error": str(exc),
                    }
                )
            else:
                images = rendered
                vision_render_meta.append(
                    {
                        "file": filename,
                        "cache_hit": render_hit,
                        "pages": result.pages,
                        "images": len(rendered),
                        "dpi": cfg.vision.dpi,
                    }
                )
        documents.append(
            PaperDocument(
                role=doc.role,
                filename=filename,
                markdown=result.markdown,
                images=images,
            )
        )
        markdown_by_file[filename] = result.markdown
        backend_by_file[filename] = outcome.backend
        _check_cancel(cancel_event)
    _emit(emit, "llm_started", model=cfg.llm.model)
    engine = ReviewEngine(
        llm_client,
        context_window=cfg.llm.context_window,
        max_images_per_request=cfg.vision.max_images_per_request,
        vision_dpi=cfg.vision.dpi,
    )
    started = time.perf_counter()
    fallback_limitation: str | None = None
    try:
        review_result, meta = engine.review(prompt, documents)
    except LlmError as exc:
        if not (
            use_vision
            and any(doc.images for doc in documents)
            and is_vision_rejection(exc)
        ):
            raise
        fallback_limitation = _vision_fallback_limitation(exc)
        text_documents = [
            PaperDocument(
                role=doc.role,
                filename=doc.filename,
                markdown=doc.markdown,
            )
            for doc in documents
        ]
        review_result, meta = engine.review(prompt, text_documents)
        review_result.limitations.append(fallback_limitation)
    duration_s = time.perf_counter() - started
    _check_cancel(cancel_event)
    _emit(
        emit,
        "llm_finished",
        mode=meta.mode,
        calls=meta.calls,
        prompt_tokens=meta.usage.prompt_tokens,
        completion_tokens=meta.usage.completion_tokens,
    )
    run_meta: dict[str, Any] = {
        "model": cfg.llm.model,
        "reasoning_effort": cfg.llm.reasoning_effort,
        "prompt_sha256": prompt_sha256(prompt),
        "mode": meta.mode,
        "usage": {
            "prompt_tokens": meta.usage.prompt_tokens,
            "completion_tokens": meta.usage.completion_tokens,
        },
        "duration_s": round(duration_s, 3),
        "extraction": extraction_meta,
    }
    if use_vision:
        vision_meta: dict[str, Any] = {
            "enabled": True,
            "dpi": cfg.vision.dpi,
            "max_images_per_request": cfg.vision.max_images_per_request,
            "images": meta.image_count,
            "batches": [
                {"document": name, "pages": list(pages)}
                for name, pages in meta.image_batches
            ],
            "render": vision_render_meta,
            "warnings": vision_warnings,
        }
        if fallback_limitation is not None:
            vision_meta["fallback"] = fallback_limitation
        run_meta["vision"] = vision_meta
    if meta.mode == "map-reduce":
        run_meta["map_reduce"] = {
            "batch_text_pages": [
                {"document": name, "pages": list(pages)}
                for name, pages in meta.text_batches
            ],
            "global_context_chars": meta.global_context_chars,
            "slice_version": "task043-global-context-v1",
        }
    if cfg.forensics.enabled:
        _run_forensics(
            paper,
            cfg=cfg,
            output_dir=output_dir,
            cache=cache,
            forensics_cache=forensics_cache,
            markdown_by_file=markdown_by_file,
            backend_by_file=backend_by_file,
            no_cache=no_cache,
            review_result=review_result,
            run_meta=run_meta,
            emit=emit,
            cancel_event=cancel_event,
        )
    llm_raw = "\n\n".join(meta.raw_outputs)
    report_dir = write_report(
        output_dir,
        paper,
        review_result,
        run_meta,
        llm_raw,
    )
    _emit(
        emit,
        "report_written",
        paper_id=paper.paper_id,
        report_dir=str(report_dir),
    )
    _emit(
        emit,
        "paper_finished",
        paper_id=paper.paper_id,
        status="ok",
    )
    return PaperOutcome(
        paper_id=paper.paper_id,
        status="ok",
        report_dir=report_dir,
        error=None,
    )


def run_review(
    paths: Sequence[Path],
    *,
    cfg: AppConfig,
    prompt: str,
    output_dir: Path,
    cache_root: Path,
    llm_client: LlmClient | None = None,
    cloud_extractors: Mapping[str, Extractor] | None = None,
    no_cache: bool = False,
    ocr_mode: str | None = None,
    batch: bool = False,
    emit: EventEmitter | None = None,
    cancel_event: threading.Event | None = None,
    vision_enabled: bool | None = None,
) -> RunSummary:
    """发现论文并串行审查，失败隔离，支持取消。

    Args:
        paths: 输入路径序列。
        cfg: 应用配置。
        prompt: 审查标准文本。
        output_dir: 报告根目录。
        cache_root: 抽取缓存根目录。
        llm_client: 可注入的 LLM 客户端；None 时按配置构建。
        cloud_extractors: 可注入的云端抽取器映射；None 时按凭据构建。
        no_cache: 为 True 时忽略抽取缓存。
        ocr_mode: 抽取模式覆盖；None 时使用配置值。
        batch: 是否启用二级文件夹批处理模式。
        emit: 事件发射器或 None。
        cancel_event: 取消事件或 None。
        vision_enabled: 视觉开关覆盖；None 时使用配置值。

    Returns:
        含各篇结果的 RunSummary。

    Raises:
        DiscoverError: 输入路径无法解析（未捕获，直接抛出）。
        ConfigError: 临时构建 LLM 客户端失败。
        RunCancelled: 运行被取消。
    """
    papers = discover_papers(paths, batch=batch)
    if llm_client is None:
        llm_client = build_llm_client(cfg)
    if cloud_extractors is None:
        cloud_extractors = build_cloud_extractors(cfg)
    cache = ExtractCache(cache_root)
    forensics_cache = ForensicsCache(cache_root)
    render_cache = RenderCache(cache_root)
    _emit(
        emit,
        "run_started",
        count=len(papers),
        papers=[paper.paper_id for paper in papers],
    )
    outcomes: list[PaperOutcome] = []
    ok_count = 0
    failed_count = 0
    try:
        for paper in papers:
            _check_cancel(cancel_event)
            try:
                outcome = review_paper(
                    paper,
                    cfg=cfg,
                    prompt=prompt,
                    output_dir=output_dir,
                    cache=cache,
                    llm_client=llm_client,
                    cloud_extractors=cloud_extractors,
                    no_cache=no_cache,
                    ocr_mode=ocr_mode,
                    emit=emit,
                    cancel_event=cancel_event,
                    forensics_cache=forensics_cache,
                    render_cache=render_cache,
                    vision_enabled=vision_enabled,
                )
            except RunCancelled:
                raise
            except Exception as exc:
                error = str(exc) or type(exc).__name__
                outcome = PaperOutcome(
                    paper_id=paper.paper_id,
                    status="failed",
                    report_dir=None,
                    error=error,
                )
                _emit(
                    emit,
                    "paper_failed",
                    paper_id=paper.paper_id,
                    error=error,
                )
            outcomes.append(outcome)
            if outcome.status == "ok":
                ok_count += 1
            else:
                failed_count += 1
    except RunCancelled:
        _emit(
            emit,
            "run_finished",
            ok=ok_count,
            failed=failed_count,
            cancelled=True,
        )
        raise
    _emit(
        emit,
        "run_finished",
        ok=ok_count,
        failed=failed_count,
        cancelled=False,
    )
    return RunSummary(outcomes=tuple(outcomes))
