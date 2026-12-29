"""PDF 页面渲染为 PNG、图像缓存与 vision 缓存键工具。

渲染纯函数式：``render_pdf_pages`` 把 PDF 每页按指定 DPI 渲染为 PNG
字节；``image_data_url`` 把 PNG 编码为 base64 data URL。渲染结果可按
``pdf sha256 + DPI + 页集 + 渲染器版本`` 缓存到与抽取缓存相同的根目录
（``<root>/render/...``）。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import struct
import tempfile
import uuid
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium

RENDER_VERSION = "1"
ALLOWED_DPIS = (100, 150, 200)
DEFAULT_DPI = 150
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

_CACHE_SUBDIR = "render"
_META_NAME = "meta.json"
_UNSAFE_PATH_CHARS = frozenset('/\\:*?"<>|')


class RenderError(RuntimeError):
    """PDF 无法打开或页面渲染失败。"""


@dataclass(frozen=True)
class PageImage:
    """单页渲染图像。

    Attributes:
        page_no: 页码（从 1 开始）。
        png_bytes: PNG 文件字节。
        width_px: 图像宽度（像素）。
        height_px: 图像高度（像素）。
        dpi: 渲染 DPI。
    """

    page_no: int
    png_bytes: bytes
    width_px: int
    height_px: int
    dpi: int


def validate_dpi(dpi: int) -> int:
    """校验 DPI 是否在白名单内。

    Args:
        dpi: 待校验 DPI。

    Returns:
        原 DPI 值。

    Raises:
        ValueError: DPI 不在 ``(100, 150, 200)`` 中。
    """
    if isinstance(dpi, bool) or dpi not in ALLOWED_DPIS:
        raise ValueError(f"dpi 仅允许 100|150|200，收到: {dpi!r}")
    return dpi


def _chunk(tag: bytes, data: bytes) -> bytes:
    """构造一个 PNG chunk（含 CRC）。

    Args:
        tag: 4 字节 chunk 类型。
        data: chunk 数据。

    Returns:
        完整 chunk 字节。
    """
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def _bgr_to_rgb(buf: bytes, width: int, height: int, stride: int) -> bytes:
    """把 pypdfium2 的 BGR 位图缓冲转为紧凑 RGB。

    Args:
        buf: 原始位图缓冲。
        width: 图像宽度（像素）。
        height: 图像高度（像素）。
        stride: 每行字节步长。

    Returns:
        紧凑排列的 RGB 字节串。
    """
    out = bytearray(width * height * 3)
    row_bytes = width * 3
    for y in range(height):
        src = buf[y * stride : y * stride + row_bytes]
        row = bytearray(row_bytes)
        row[0::3] = src[2::3]
        row[1::3] = src[1::3]
        row[2::3] = src[0::3]
        out[y * row_bytes : (y + 1) * row_bytes] = row
    return bytes(out)


def encode_png_rgb(width: int, height: int, rgb: bytes) -> bytes:
    """把紧凑 RGB 像素编码为 PNG 字节（纯标准库）。

    Args:
        width: 图像宽度（像素）。
        height: 图像高度（像素）。
        rgb: 长度为 ``width * height * 3`` 的 RGB 字节串。

    Returns:
        PNG 文件字节。
    """
    raw = bytearray()
    row_len = width * 3
    for y in range(height):
        raw.append(0)
        raw.extend(rgb[y * row_len : (y + 1) * row_len])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        PNG_SIGNATURE
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + _chunk(b"IEND", b"")
    )


def render_pdf_pages(
    pdf_path: Path,
    *,
    dpi: int = DEFAULT_DPI,
    pages: Sequence[int] | None = None,
) -> tuple[PageImage, ...]:
    """将 PDF 的指定页（默认全部页）渲染为 PNG。

    Args:
        pdf_path: PDF 文件路径。
        dpi: 渲染 DPI，仅允许 100/150/200。
        pages: 1 起始页码序列；None 表示全部页面。

    Returns:
        按页码升序排列的 ``PageImage`` 元组。

    Raises:
        ValueError: dpi 非法或页码越界/重复。
        RenderError: PDF 无法打开或渲染失败。
    """
    validate_dpi(dpi)
    path = Path(pdf_path)
    try:
        doc = pdfium.PdfDocument(str(path))
    except Exception as exc:
        raise RenderError(f"无法打开 PDF：{path}：{exc}") from exc
    try:
        total = len(doc)
        if pages is None:
            page_numbers = list(range(1, total + 1))
        else:
            page_numbers = sorted(pages)
            if not page_numbers:
                raise ValueError("pages 不能为空")
            if len(set(page_numbers)) != len(page_numbers):
                raise ValueError("pages 不能包含重复页码")
            if page_numbers[0] < 1 or page_numbers[-1] > total:
                raise ValueError(
                    f"页码越界：PDF 共 {total} 页，收到 {page_numbers}"
                )
        scale = dpi / 72.0
        images: list[PageImage] = []
        for page_no in page_numbers:
            try:
                page = doc[page_no - 1]
                bitmap = page.render(scale=scale)
                width, height = bitmap.width, bitmap.height
                rgb = _bgr_to_rgb(
                    bytes(bitmap.buffer),
                    width,
                    height,
                    bitmap.stride,
                )
                png_bytes = encode_png_rgb(width, height, rgb)
            except Exception as exc:
                raise RenderError(
                    f"渲染失败：{path} 第 {page_no} 页：{exc}"
                ) from exc
            images.append(
                PageImage(
                    page_no=page_no,
                    png_bytes=png_bytes,
                    width_px=width,
                    height_px=height,
                    dpi=dpi,
                )
            )
        return tuple(images)
    finally:
        doc.close()


def image_data_url(png_bytes: bytes) -> str:
    """把 PNG 字节编码为 base64 data URL。

    Args:
        png_bytes: PNG 文件字节。

    Returns:
        ``data:image/png;base64,...`` 字符串。
    """
    encoded = base64.b64encode(png_bytes).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def png_sha256(png_bytes: bytes) -> str:
    """返回 PNG 字节的 sha256 十六进制摘要。

    Args:
        png_bytes: PNG 文件字节。

    Returns:
        64 位小写十六进制摘要。
    """
    return hashlib.sha256(png_bytes).hexdigest()


def _normalize_pages(pages: Sequence[int] | None) -> list[int]:
    """规范化页集为升序列表。

    Args:
        pages: 1 起始页码序列；None 表示全部页（用空列表作占位）。

    Returns:
        升序页码列表。
    """
    if pages is None:
        return []
    return sorted(int(page) for page in pages)


def vision_cache_key(
    pdf_sha256: str,
    *,
    enabled: bool,
    dpi: int,
    pages: Sequence[int] | None = None,
) -> str:
    """计算纳入 vision 参数的 sha256 缓存键。

    Args:
        pdf_sha256: PDF 内容 sha256。
        enabled: vision 开关。
        dpi: 渲染 DPI。
        pages: 参与渲染的页集；None 表示全部页。

    Returns:
        64 位十六进制缓存键。
    """
    payload = {
        "pdf_sha256": pdf_sha256,
        "enabled": bool(enabled),
        "dpi": int(dpi),
        "pages": _normalize_pages(pages),
        "render_version": RENDER_VERSION,
    }
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def render_cache_key(
    pdf_sha256: str,
    *,
    dpi: int,
    pages: Sequence[int] | None = None,
) -> str:
    """计算渲染缓存键（等价于 vision 开启态的缓存键）。

    Args:
        pdf_sha256: PDF 内容 sha256。
        dpi: 渲染 DPI。
        pages: 页集；None 表示全部页。

    Returns:
        64 位十六进制缓存键。
    """
    return vision_cache_key(
        pdf_sha256,
        enabled=True,
        dpi=dpi,
        pages=pages,
    )


def _validate_segment(value: str, label: str) -> None:
    """校验路径片段是否为安全单级目录名。

    Args:
        value: 待校验片段。
        label: 错误消息中的字段名。

    Raises:
        ValueError: 片段非法。
    """
    if not isinstance(value, str) or not value or value in {".", ".."}:
        raise ValueError(f"非法缓存键 {label}: {value!r}")
    if ".." in value or value != value.strip():
        raise ValueError(f"非法缓存键 {label}: {value!r}")
    if any(char in _UNSAFE_PATH_CHARS for char in value):
        raise ValueError(f"非法缓存键 {label}: {value!r}")
    if any(ord(char) < 32 for char in value):
        raise ValueError(f"非法缓存键 {label}: {value!r}")


def _utc_now_iso() -> str:
    """返回当前 UTC 时间的 ISO 8601 字符串。

    Returns:
        以 Z 结尾的时间字符串。
    """
    now = datetime.now(UTC).isoformat(timespec="seconds")
    return now.replace("+00:00", "Z")


def _remove_path(path: Path) -> None:
    """删除文件或目录，忽略不存在的路径。

    Args:
        path: 待删除路径。
    """
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    elif path.exists():
        path.unlink(missing_ok=True)


def _parse_cached_meta(
    meta: object,
) -> tuple[int, tuple[int, ...], str] | None:
    """校验渲染缓存元数据。

    Args:
        meta: meta.json 解析结果。

    Returns:
        合法时返回 ``(dpi, pages, key)``，否则返回 None。
    """
    if not isinstance(meta, dict):
        return None
    dpi = meta.get("dpi")
    pages = meta.get("pages")
    key = meta.get("key")
    created_at = meta.get("created_at")
    version = meta.get("render_version")
    if not isinstance(dpi, int) or isinstance(dpi, bool):
        return None
    if dpi not in ALLOWED_DPIS:
        return None
    if not isinstance(pages, list) or not all(
        isinstance(item, int) and not isinstance(item, bool) for item in pages
    ):
        return None
    if not isinstance(key, str) or version != RENDER_VERSION:
        return None
    if not isinstance(created_at, str):
        return None
    try:
        datetime.fromisoformat(created_at)
    except ValueError:
        return None
    return dpi, tuple(pages), key


class RenderCache:
    """页面渲染 PNG 缓存，与抽取缓存共用根目录。

    目录结构为
    ``<root>/render/<pdf_sha256>/<dpi>-<cache_key 前 16 位>/``，内含
    ``meta.json`` 与 ``page-0001.png`` 等文件。任一文件缺失或损坏均视
    作未命中。
    """

    def __init__(self, root: Path) -> None:
        """初始化渲染缓存。

        Args:
            root: 缓存根目录（与 ``ExtractCache`` 相同）。
        """
        self._root = Path(root)

    def _target_dir(
        self,
        pdf_sha256: str,
        dpi: int,
        pages: Sequence[int] | None,
    ) -> tuple[Path, str]:
        """校验键并返回目标目录与缓存键。

        Args:
            pdf_sha256: PDF 内容 sha256。
            dpi: 渲染 DPI。
            pages: 页集；None 表示全部页。

        Returns:
            元组 ``(目标目录, 完整缓存键)``。

        Raises:
            ValueError: 缓存键非法或 dpi 非白名单值。
        """
        validate_dpi(dpi)
        _validate_segment(pdf_sha256, "pdf_sha256")
        key = render_cache_key(pdf_sha256, dpi=dpi, pages=pages)
        directory = (
            self._root / _CACHE_SUBDIR / pdf_sha256 / f"{dpi}-{key[:16]}"
        )
        return directory, key

    def get(
        self,
        pdf_sha256: str,
        *,
        dpi: int,
        pages: Sequence[int] | None = None,
    ) -> tuple[PageImage, ...] | None:
        """读取缓存的页面图像。

        Args:
            pdf_sha256: PDF 内容 sha256。
            dpi: 渲染 DPI。
            pages: 页集；None 表示全部页（以 meta 中页集为准）。

        Returns:
            命中时返回 ``PageImage`` 元组；否则返回 None。
        """
        if pages is None:
            candidates = self._candidate_dirs(pdf_sha256, dpi)
        else:
            target, _ = self._target_dir(pdf_sha256, dpi, pages)
            candidates = [target] if target.is_dir() else []
        for candidate in candidates:
            loaded = self._load_dir(
                candidate,
                pdf_sha256,
                dpi=dpi,
                expected_pages=pages,
            )
            if loaded is not None:
                return loaded
        return None

    def _candidate_dirs(self, pdf_sha256: str, dpi: int) -> list[Path]:
        """列出某 PDF 某 DPI 下的候选缓存目录。

        Args:
            pdf_sha256: PDF 内容 sha256。
            dpi: 渲染 DPI。

        Returns:
            目录名以 ``<dpi>-`` 开头的候选目录列表。
        """
        validate_dpi(dpi)
        _validate_segment(pdf_sha256, "pdf_sha256")
        base = self._root / _CACHE_SUBDIR / pdf_sha256
        if not base.is_dir():
            return []
        prefix = f"{dpi}-"
        return sorted(
            path
            for path in base.iterdir()
            if path.is_dir() and path.name.startswith(prefix)
        )

    def _load_dir(
        self,
        target: Path,
        pdf_sha256: str,
        *,
        dpi: int,
        expected_pages: Sequence[int] | None,
    ) -> tuple[PageImage, ...] | None:
        """从指定缓存目录加载并校验页面图像。

        Args:
            target: 缓存目录。
            pdf_sha256: PDF 内容 sha256。
            dpi: 渲染 DPI。
            expected_pages: 期望页集；None 表示接受任意已存页集。

        Returns:
            命中时返回 ``PageImage`` 元组；否则返回 None。
        """
        if not target.is_dir():
            return None
        try:
            meta = json.loads(
                (target / _META_NAME).read_bytes().decode("utf-8")
            )
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        parsed = _parse_cached_meta(meta)
        if parsed is None:
            return None
        stored_dpi, stored_pages, stored_key = parsed
        if stored_dpi != dpi:
            return None
        expected_key = render_cache_key(
            pdf_sha256,
            dpi=dpi,
            pages=stored_pages,
        )
        if stored_key != expected_key:
            return None
        if target.name != f"{dpi}-{expected_key[:16]}":
            return None
        if expected_pages is not None and stored_pages != tuple(
            sorted(expected_pages)
        ):
            return None
        images: list[PageImage] = []
        for page_no in stored_pages:
            try:
                png = (target / f"page-{page_no:04d}.png").read_bytes()
            except OSError:
                return None
            if not png.startswith(PNG_SIGNATURE):
                return None
            width, height = _png_dimensions(png)
            if width <= 0 or height <= 0:
                return None
            images.append(
                PageImage(
                    page_no=page_no,
                    png_bytes=png,
                    width_px=width,
                    height_px=height,
                    dpi=stored_dpi,
                )
            )
        return tuple(images)

    def put(
        self,
        pdf_sha256: str,
        *,
        images: Sequence[PageImage],
    ) -> Path:
        """写入页面图像缓存，目标已存在时覆盖。

        Args:
            pdf_sha256: PDF 内容 sha256。
            images: 待缓存的页面图像，须同一 DPI 且页码唯一。

        Returns:
            写入的目标缓存目录路径。

        Raises:
            ValueError: 图像为空、DPI 不一致或页码重复。
        """
        if not images:
            raise ValueError("images 不能为空")
        dpi = images[0].dpi
        validate_dpi(dpi)
        if any(image.dpi != dpi for image in images):
            raise ValueError("images 的 DPI 必须一致")
        pages = sorted(image.page_no for image in images)
        if len(set(pages)) != len(pages):
            raise ValueError("images 页码不能重复")
        target, key = self._target_dir(pdf_sha256, dpi, pages)
        parent = target.parent
        parent.mkdir(parents=True, exist_ok=True)
        temp_dir: Path | None = Path(
            tempfile.mkdtemp(prefix=".tmp-", dir=parent)
        )
        backup_dir: Path | None = None
        success = False
        try:
            for image in images:
                (temp_dir / f"page-{image.page_no:04d}.png").write_bytes(
                    image.png_bytes
                )
            meta: dict[str, Any] = {
                "dpi": dpi,
                "pages": pages,
                "key": key,
                "render_version": RENDER_VERSION,
                "created_at": _utc_now_iso(),
            }
            meta_text = json.dumps(meta, ensure_ascii=False, indent=2) + "\n"
            (temp_dir / _META_NAME).write_bytes(meta_text.encode("utf-8"))
            if target.exists():
                backup_dir = parent / f".old-{uuid.uuid4().hex}"
                os.replace(target, backup_dir)
            try:
                os.replace(temp_dir, target)
            except OSError:
                if backup_dir is not None and backup_dir.exists():
                    os.replace(backup_dir, target)
                    backup_dir = None
                raise
            temp_dir = None
            success = True
            return target
        finally:
            if temp_dir is not None:
                _remove_path(temp_dir)
            if backup_dir is not None:
                if success:
                    _remove_path(backup_dir)
                elif not target.exists():
                    try:
                        os.replace(backup_dir, target)
                    except OSError:
                        _remove_path(backup_dir)


def _png_dimensions(png_bytes: bytes) -> tuple[int, int]:
    """从 PNG IHDR 读取宽高。

    Args:
        png_bytes: PNG 字节（至少含 signature + IHDR）。

    Returns:
        元组 ``(width, height)``；非法时返回 ``(0, 0)``。
    """
    if len(png_bytes) < 24 or not png_bytes.startswith(PNG_SIGNATURE):
        return 0, 0
    width, height = struct.unpack(">II", png_bytes[16:24])
    return int(width), int(height)
