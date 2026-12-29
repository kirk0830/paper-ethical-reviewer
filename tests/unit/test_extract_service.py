"""抽取编排（service.py）的单元测试：模式、降级链与缓存行为。"""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from paper_ethical_reviewer.extract.base import (
    ExtractionError,
    ExtractionResult,
)
from paper_ethical_reviewer.extract.cache import ExtractCache
from paper_ethical_reviewer.extract.service import (
    ExtractOutcome,
    extract_pdf,
)


def _load_pdf_factory() -> ModuleType:
    """从 fixtures 目录加载自造 PDF 工厂模块。

    Returns:
        已执行的 pdf_factory 模块。
    """
    path = Path(__file__).resolve().parents[1] / "fixtures" / "pdf_factory.py"
    spec = importlib.util.spec_from_file_location("pdf_factory", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载 pdf_factory")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_factory = _load_pdf_factory()


class FakeExtractor:
    """可控的假抽取器：记录调用次数，可按配置返回结果或抛错。"""

    def __init__(
        self,
        name: str,
        *,
        version: str = "1",
        result: ExtractionResult | None = None,
        error: Exception | None = None,
    ) -> None:
        """初始化假抽取器。

        Args:
            name: 后端名。
            version: 后端版本。
            result: 正常返回的结果。
            error: 非 None 时抽取抛出该异常。
        """
        self.name = name
        self.version = version
        self.calls: list[Path] = []
        self._result = result
        self._error = error

    def extract(self, pdf_path: Path) -> ExtractionResult:
        """记录调用并返回预设结果或抛错。

        Args:
            pdf_path: PDF 路径。

        Returns:
            预设的抽取结果。

        Raises:
            Exception: 预设异常非 None 时抛出。
        """
        self.calls.append(pdf_path)
        if self._error is not None:
            raise self._error
        assert self._result is not None
        return self._result


def _result(
    backend: str,
    *,
    version: str = "1",
    quality_ok: bool = True,
    markdown: str | None = None,
) -> ExtractionResult:
    """构造抽取结果样本。

    Args:
        backend: 后端名。
        version: 后端版本。
        quality_ok: 质量结论。
        markdown: Markdown 文本；缺省时由后端名生成。

    Returns:
        抽取结果实例。
    """
    return ExtractionResult(
        markdown=markdown or f"<!-- page: 1 -->\n{backend} text",
        pages=1,
        backend=backend,
        backend_version=version,
        quality_ok=quality_ok,
        warnings=(),
    )


@pytest.fixture()
def pdf_env(tmp_path: Path) -> tuple[Path, str, ExtractCache]:
    """构造自造 PDF 文件、sha256 与临时缓存。

    Args:
        tmp_path: pytest 临时目录。

    Returns:
        元组 ``(pdf_path, sha256, cache)``。
    """
    data = _factory.single_column_pdf()
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(data)
    sha256 = hashlib.sha256(data).hexdigest()
    cache = ExtractCache(tmp_path / "cache")
    return pdf_path, sha256, cache


def test_local_mode_ok_and_cache_hit(
    pdf_env: tuple[Path, str, ExtractCache],
) -> None:
    """Local 模式成功返回并写缓存，二次调用命中缓存。"""
    pdf_path, sha256, cache = pdf_env
    local = FakeExtractor("pypdfium2", result=_result("pypdfium2"))

    first = extract_pdf(
        pdf_path, sha256, mode="local", cache=cache, local=local
    )
    second = extract_pdf(
        pdf_path,
        sha256,
        mode="local",
        cache=cache,
        local=local,
    )

    assert isinstance(first, ExtractOutcome)
    assert first.cache_hit is False
    assert first.backend == "pypdfium2"
    assert first.result.backend == "pypdfium2"
    assert second.cache_hit is True
    assert second.backend == "pypdfium2"
    assert len(local.calls) == 1
    stored = cache.get(sha256, "pypdfium2", "1")
    assert stored is not None
    assert stored.markdown == first.result.markdown


def test_local_mode_requires_extractor(
    pdf_env: tuple[Path, str, ExtractCache],
) -> None:
    """Local 模式未提供本地抽取器时报错。"""
    pdf_path, sha256, cache = pdf_env
    with pytest.raises(ExtractionError, match="本地"):
        extract_pdf(pdf_path, sha256, mode="local", cache=cache)


def test_local_mode_extractor_error_propagates(
    pdf_env: tuple[Path, str, ExtractCache],
) -> None:
    """Local 模式本地抽取失败时报错。"""
    pdf_path, sha256, cache = pdf_env
    local = FakeExtractor(
        "pypdfium2",
        error=ExtractionError("bad pdf"),
    )
    with pytest.raises(ExtractionError, match="bad pdf"):
        extract_pdf(pdf_path, sha256, mode="local", cache=cache, local=local)


def test_auto_mode_quality_ok_skips_cloud(
    pdf_env: tuple[Path, str, ExtractCache],
) -> None:
    """Auto 模式本地合格时不调用云端后端。"""
    pdf_path, sha256, cache = pdf_env
    local = FakeExtractor("pypdfium2", result=_result("pypdfium2"))
    cloud = FakeExtractor("mineru-api", result=_result("mineru-api"))

    outcome = extract_pdf(
        pdf_path,
        sha256,
        mode="auto",
        cache=cache,
        local=local,
        cloud_extractors={"mineru": cloud},
        cloud_order=("mineru",),
    )

    assert outcome.backend == "pypdfium2"
    assert outcome.cache_hit is False
    assert cloud.calls == []
    assert local.calls == [pdf_path]


def test_auto_mode_requires_local(
    pdf_env: tuple[Path, str, ExtractCache],
) -> None:
    """Auto 模式必须提供本地抽取器。"""
    pdf_path, sha256, cache = pdf_env
    with pytest.raises(ExtractionError, match="本地"):
        extract_pdf(pdf_path, sha256, mode="auto", cache=cache)


def test_auto_mode_bad_quality_goes_to_primary(
    pdf_env: tuple[Path, str, ExtractCache],
) -> None:
    """Auto 本地 quality_ok=False 时走主云端，且本地不合格结果入缓存。"""
    pdf_path, sha256, cache = pdf_env
    local = FakeExtractor(
        "pypdfium2",
        result=_result("pypdfium2", quality_ok=False),
    )
    primary = FakeExtractor("mineru-api", result=_result("mineru-api"))

    outcome = extract_pdf(
        pdf_path,
        sha256,
        mode="auto",
        cache=cache,
        local=local,
        cloud_extractors={"mineru": primary},
        cloud_order=("mineru",),
    )

    assert outcome.backend == "mineru-api"
    assert outcome.result.backend == "mineru-api"
    assert outcome.cache_hit is False
    assert primary.calls == [pdf_path]
    stored_local = cache.get(sha256, "pypdfium2", "1")
    assert stored_local is not None
    assert stored_local.quality_ok is False


def test_auto_mode_primary_failure_falls_back(
    pdf_env: tuple[Path, str, ExtractCache],
) -> None:
    """主云端失败时自动降级到备用云端。"""
    pdf_path, sha256, cache = pdf_env
    local = FakeExtractor(
        "pypdfium2",
        result=_result("pypdfium2", quality_ok=False),
    )
    primary = FakeExtractor(
        "mineru-api",
        error=ExtractionError("quota exceeded"),
    )
    backup = FakeExtractor("paddleocr-api", result=_result("paddleocr-api"))

    outcome = extract_pdf(
        pdf_path,
        sha256,
        mode="auto",
        cache=cache,
        local=local,
        cloud_extractors={"mineru": primary, "paddleocr": backup},
        cloud_order=("mineru", "paddleocr"),
    )

    assert outcome.backend == "paddleocr-api"
    assert outcome.cache_hit is False
    assert len(primary.calls) == 1
    assert len(backup.calls) == 1


def test_auto_mode_primary_cache_hit_skips_call(
    pdf_env: tuple[Path, str, ExtractCache],
) -> None:
    """主云端缓存命中时不调用主备抽取器。"""
    pdf_path, sha256, cache = pdf_env
    cache.put(
        sha256,
        "mineru-api",
        "1",
        _result("mineru-api", markdown="cached primary"),
    )
    local = FakeExtractor(
        "pypdfium2",
        result=_result("pypdfium2", quality_ok=False),
    )
    primary = FakeExtractor("mineru-api", result=_result("mineru-api"))
    backup = FakeExtractor("paddleocr-api", result=_result("paddleocr-api"))

    outcome = extract_pdf(
        pdf_path,
        sha256,
        mode="auto",
        cache=cache,
        local=local,
        cloud_extractors={"mineru": primary, "paddleocr": backup},
        cloud_order=("mineru", "paddleocr"),
    )

    assert outcome.cache_hit is True
    assert outcome.backend == "mineru-api"
    assert outcome.result.markdown == "cached primary"
    assert primary.calls == []
    assert backup.calls == []


def test_auto_mode_local_error_then_cloud(
    pdf_env: tuple[Path, str, ExtractCache],
) -> None:
    """本地抛 ExtractionError 时仍走云端链。"""
    pdf_path, sha256, cache = pdf_env
    local = FakeExtractor("pypdfium2", error=ExtractionError("broken"))
    primary = FakeExtractor("mineru-api", result=_result("mineru-api"))

    outcome = extract_pdf(
        pdf_path,
        sha256,
        mode="auto",
        cache=cache,
        local=local,
        cloud_extractors={"mineru": primary},
        cloud_order=("mineru",),
    )

    assert outcome.backend == "mineru-api"


def test_auto_mode_no_cloud_raises_with_reason(
    pdf_env: tuple[Path, str, ExtractCache],
) -> None:
    """Auto 本地不合格且云端链为空时报错并说明原因。"""
    pdf_path, sha256, cache = pdf_env
    local = FakeExtractor(
        "pypdfium2",
        result=_result("pypdfium2", quality_ok=False),
    )

    with pytest.raises(ExtractionError) as excinfo:
        extract_pdf(pdf_path, sha256, mode="auto", cache=cache, local=local)

    message = str(excinfo.value)
    assert "本地文本层不合格" in message
    assert "云端" in message


def test_auto_mode_local_error_and_cloud_failure_message(
    pdf_env: tuple[Path, str, ExtractCache],
) -> None:
    """Auto 本地失败且云端全失败时错误消息汇总两边原因。"""
    pdf_path, sha256, cache = pdf_env
    local = FakeExtractor("pypdfium2", error=ExtractionError("broken pdf"))
    primary = FakeExtractor(
        "mineru-api",
        error=ExtractionError("auth failed"),
    )

    with pytest.raises(ExtractionError) as excinfo:
        extract_pdf(
            pdf_path,
            sha256,
            mode="auto",
            cache=cache,
            local=local,
            cloud_extractors={"mineru": primary},
            cloud_order=("mineru",),
        )

    message = str(excinfo.value)
    assert "broken pdf" in message
    assert "auth failed" in message


def test_always_mode_uses_primary(
    pdf_env: tuple[Path, str, ExtractCache],
) -> None:
    """Always 模式不需要本地抽取器，直接走云端主后端。"""
    pdf_path, sha256, cache = pdf_env
    primary = FakeExtractor("mineru-api", result=_result("mineru-api"))
    backup = FakeExtractor("paddleocr-api", result=_result("paddleocr-api"))

    outcome = extract_pdf(
        pdf_path,
        sha256,
        mode="always",
        cache=cache,
        cloud_extractors={"mineru": primary, "paddleocr": backup},
        cloud_order=("mineru", "paddleocr"),
    )

    assert outcome.backend == "mineru-api"
    assert outcome.cache_hit is False
    assert primary.calls == [pdf_path]
    assert backup.calls == []


def test_always_mode_skips_order_entries_missing_from_mapping(
    pdf_env: tuple[Path, str, ExtractCache],
) -> None:
    """cloud_order 中未配置的后端被跳过。"""
    pdf_path, sha256, cache = pdf_env
    backup = FakeExtractor("paddleocr-api", result=_result("paddleocr-api"))

    outcome = extract_pdf(
        pdf_path,
        sha256,
        mode="always",
        cache=cache,
        cloud_extractors={"paddleocr": backup},
        cloud_order=("mineru", "paddleocr"),
    )

    assert outcome.backend == "paddleocr-api"


def test_always_mode_all_fail_raises_with_summary(
    pdf_env: tuple[Path, str, ExtractCache],
) -> None:
    """云端链全部失败时报错并汇总各后端原因。"""
    pdf_path, sha256, cache = pdf_env
    primary = FakeExtractor("mineru-api", error=ExtractionError("first boom"))
    backup = FakeExtractor(
        "paddleocr-api",
        error=RuntimeError("second boom"),
    )

    with pytest.raises(ExtractionError) as excinfo:
        extract_pdf(
            pdf_path,
            sha256,
            mode="always",
            cache=cache,
            cloud_extractors={"mineru": primary, "paddleocr": backup},
            cloud_order=("mineru", "paddleocr"),
        )

    message = str(excinfo.value)
    assert "mineru: first boom" in message
    assert "paddleocr: second boom" in message


def test_always_mode_empty_chain_raises(
    pdf_env: tuple[Path, str, ExtractCache],
) -> None:
    """云端链为空时报错。"""
    pdf_path, sha256, cache = pdf_env
    with pytest.raises(ExtractionError, match="云端 OCR 链为空"):
        extract_pdf(pdf_path, sha256, mode="always", cache=cache)


def test_no_cache_forces_reextract_and_updates_cache(
    pdf_env: tuple[Path, str, ExtractCache],
) -> None:
    """no_cache=True 跳过缓存读取并强制重抽，结果写回缓存。"""
    pdf_path, sha256, cache = pdf_env
    cache.put(
        sha256,
        "pypdfium2",
        "1",
        _result("pypdfium2", markdown="stale markdown"),
    )
    fresh = _result("pypdfium2", markdown="fresh markdown")
    local = FakeExtractor("pypdfium2", result=fresh)

    outcome = extract_pdf(
        pdf_path,
        sha256,
        mode="local",
        cache=cache,
        local=local,
        no_cache=True,
    )

    assert outcome.cache_hit is False
    assert outcome.result.markdown == "fresh markdown"
    assert len(local.calls) == 1
    stored = cache.get(sha256, "pypdfium2", "1")
    assert stored is not None
    assert stored.markdown == "fresh markdown"


def test_invalid_mode_raises_value_error(
    pdf_env: tuple[Path, str, ExtractCache],
) -> None:
    """未知抽取模式抛 ValueError。"""
    pdf_path, sha256, cache = pdf_env
    with pytest.raises(ValueError, match="模式"):
        extract_pdf(pdf_path, sha256, mode="fast", cache=cache)
