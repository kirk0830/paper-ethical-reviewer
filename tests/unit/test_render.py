"""render 模块单元测试：合成 PDF 渲染、DPI 参数化、data URL 与缓存。"""

from __future__ import annotations

import base64
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from paper_ethical_reviewer.render import (
    ALLOWED_DPIS,
    PNG_SIGNATURE,
    RenderCache,
    RenderError,
    encode_png_rgb,
    image_data_url,
    png_sha256,
    render_cache_key,
    render_pdf_pages,
    validate_dpi,
    vision_cache_key,
)


def _load_factory() -> ModuleType:
    """从 fixtures 加载自造 PDF 工厂模块。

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


_factory = _load_factory()


def _write_pdf(tmp_path: Path, data: bytes, name: str = "sample.pdf") -> Path:
    """写入合成 PDF 并返回路径。

    Args:
        tmp_path: pytest 临时目录。
        data: PDF 字节。
        name: 文件名。

    Returns:
        PDF 路径。
    """
    path = tmp_path / name
    path.write_bytes(data)
    return path


@pytest.mark.parametrize(
    ("dpi", "expected_width", "expected_height"),
    [
        (100, 850, 1100),
        (150, 1275, 1651),
        (200, 1700, 2200),
    ],
)
def test_render_pages_dimensions_follow_dpi(
    tmp_path: Path,
    dpi: int,
    expected_width: int,
    expected_height: int,
) -> None:
    """合成 612×792pt 页面按 DPI 渲染出对应像素尺寸与合法 PNG。"""
    pdf_path = _write_pdf(tmp_path, _factory.single_column_pdf())
    images = render_pdf_pages(pdf_path, dpi=dpi)
    assert len(images) == 1
    image = images[0]
    assert image.page_no == 1
    assert image.dpi == dpi
    assert image.width_px == expected_width
    assert image.height_px == expected_height
    assert image.png_bytes.startswith(PNG_SIGNATURE)
    assert png_sha256(image.png_bytes) == png_sha256(image.png_bytes)


def test_render_pages_subset_and_order(tmp_path: Path) -> None:
    """Pages 参数按升序仅渲染指定页。"""
    pdf_path = _write_pdf(tmp_path, _factory.multi_page_pdf())
    images = render_pdf_pages(pdf_path, dpi=100, pages=[2])
    assert [image.page_no for image in images] == [2]
    both = render_pdf_pages(pdf_path, dpi=100)
    assert [image.page_no for image in both] == [1, 2]
    assert len(images[0].png_bytes) > 0


@pytest.mark.parametrize("pages", [[0], [3], [1, 1], []])
def test_render_pages_invalid_selection_raises(
    tmp_path: Path, pages: list[int]
) -> None:
    """越界、重复或空页集抛出 ValueError。"""
    pdf_path = _write_pdf(tmp_path, _factory.multi_page_pdf())
    with pytest.raises(ValueError):
        render_pdf_pages(pdf_path, dpi=150, pages=pages)


def test_validate_dpi_whitelist() -> None:
    """DPI 仅允许 100/150/200。"""
    assert ALLOWED_DPIS == (100, 150, 200)
    for dpi in ALLOWED_DPIS:
        assert validate_dpi(dpi) == dpi
    for bad in (72, 300, 0, -100):
        with pytest.raises(ValueError):
            validate_dpi(bad)
    with pytest.raises(ValueError):
        validate_dpi(True)


def test_render_invalid_pdf_raises_render_error(tmp_path: Path) -> None:
    """损坏 PDF 抛出 RenderError。"""
    pdf_path = _write_pdf(tmp_path, _factory.broken_pdf())
    with pytest.raises(RenderError):
        render_pdf_pages(pdf_path, dpi=100)


def test_image_data_url_format() -> None:
    """Data URL 前缀正确且 base64 可还原原字节。"""
    png = encode_png_rgb(2, 1, bytes([255, 0, 0, 0, 255, 0]))
    assert png.startswith(PNG_SIGNATURE)
    url = image_data_url(png)
    prefix = "data:image/png;base64,"
    assert url.startswith(prefix)
    decoded = base64.b64decode(url[len(prefix) :])
    assert decoded == png


def test_vision_cache_key_differs_by_enabled_dpi_and_pages() -> None:
    """缓存键纳入 enabled/dpi/页集，任一不同即不同键。"""
    base = vision_cache_key("abc123", enabled=True, dpi=150, pages=[1, 2])
    assert len(base) == 64
    assert base == vision_cache_key(
        "abc123", enabled=True, dpi=150, pages=[2, 1]
    )
    assert base != vision_cache_key(
        "abc123", enabled=False, dpi=150, pages=[1, 2]
    )
    assert base != vision_cache_key(
        "abc123", enabled=True, dpi=100, pages=[1, 2]
    )
    assert base != vision_cache_key("abc123", enabled=True, dpi=150, pages=[1])
    assert base != vision_cache_key(
        "other", enabled=True, dpi=150, pages=[1, 2]
    )
    assert render_cache_key("abc123", dpi=150, pages=[1, 2]) == base


def test_render_cache_round_trip_and_dpi_isolation(tmp_path: Path) -> None:
    """渲染缓存可读回，且不同 DPI 不串缓存。"""
    pdf_path = _write_pdf(tmp_path, _factory.single_column_pdf())
    cache = RenderCache(tmp_path / "cache")
    assert cache.get("sha-a", dpi=150) is None
    images_150 = render_pdf_pages(pdf_path, dpi=150)
    target = cache.put("sha-a", images=images_150)
    assert target.is_dir()
    assert (tmp_path / "cache" / "render" / "sha-a").is_dir()
    loaded = cache.get("sha-a", dpi=150)
    assert loaded is not None
    assert len(loaded) == 1
    assert loaded[0].png_bytes == images_150[0].png_bytes
    assert loaded[0].width_px == 1275
    assert loaded[0].height_px == 1651
    assert cache.get("sha-a", dpi=100) is None
    assert cache.get("sha-a", dpi=150, pages=[1]) is not None
    assert cache.get("sha-a", dpi=150, pages=[2]) is None


def test_render_cache_corrupt_or_missing_file_misses(tmp_path: Path) -> None:
    """缓存文件缺失或元数据损坏时视为未命中。"""
    pdf_path = _write_pdf(tmp_path, _factory.single_column_pdf())
    cache = RenderCache(tmp_path / "cache")
    target = cache.put("sha-b", images=render_pdf_pages(pdf_path, dpi=100))
    (target / "page-0001.png").unlink()
    assert cache.get("sha-b", dpi=100) is None
    cache.put("sha-b", images=render_pdf_pages(pdf_path, dpi=100))
    (target / "meta.json").write_text("not-json", encoding="utf-8")
    assert cache.get("sha-b", dpi=100) is None


def test_render_cache_rejects_inconsistent_images(tmp_path: Path) -> None:
    """写入时图像 DPI 不一致或页码重复抛出 ValueError。"""
    cache = RenderCache(tmp_path / "cache")
    pdf_path = _write_pdf(tmp_path, _factory.single_column_pdf())
    image_100 = render_pdf_pages(pdf_path, dpi=100)[0]
    image_150 = render_pdf_pages(pdf_path, dpi=150)[0]
    with pytest.raises(ValueError):
        cache.put("sha-c", images=[])
    with pytest.raises(ValueError):
        cache.put("sha-c", images=[image_100, image_150])
    with pytest.raises(ValueError):
        cache.put("sha-c", images=[image_100, image_100])
