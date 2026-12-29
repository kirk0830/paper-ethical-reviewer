"""纯 Python 构造最小 PDF 的自造测试样本工厂。

只依赖标准库：按 PDF 对象表与 xref 规则拼出 Catalog、Pages、Page、
Contents 与内置 Helvetica 字体，文本操作使用
``BT /F1 size Tf x y Td (text) Tj ET``。含非 Latin-1 字符的文本改用
带 ToUnicode CMap 的 Helvetica 字体，以便 pypdfium2 还原 Unicode 文本。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

PAGE_WIDTH = 612.0
PAGE_HEIGHT = 792.0

_BFCHAR_CHUNK = 100


@dataclass(frozen=True)
class TextOp:
    """一条文本绘制操作。

    Attributes:
        x: 文本起点横坐标。
        y: 文本基线纵坐标。
        text: 待绘制文本。
        font_size: 字号（PDF 点）。
    """

    x: float
    y: float
    text: str
    font_size: float = 12.0


@dataclass(frozen=True)
class PageSpec:
    """单页规格。

    Attributes:
        ops: 文本操作元组；为空表示无文本层页面。
        width: 页面宽度。
        height: 页面高度。
    """

    ops: tuple[TextOp, ...] = ()
    width: float = PAGE_WIDTH
    height: float = PAGE_HEIGHT


def _uses_custom_font(text: str) -> bool:
    """判断文本是否需要 ToUnicode 自定义字体。

    Args:
        text: 待绘制文本。

    Returns:
        存在码点大于 255 的字符时返回 True。
    """
    return any(ord(char) > 255 for char in text)


def _escape_literal(data: bytes) -> bytes:
    """把字节串转义为 PDF 字面字符串内容（不含外层括号）。

    Args:
        data: 原始字节串。

    Returns:
        转义后的字节串。
    """
    escaped = bytearray()
    for byte in data:
        if byte in (0x28, 0x29, 0x5C):
            escaped.extend(b"\\")
            escaped.append(byte)
        elif 0x20 <= byte <= 0x7E:
            escaped.append(byte)
        else:
            escaped.extend(f"\\{byte:03o}".encode("ascii"))
    return bytes(escaped)


def _build_tounicode_cmap(char_to_code: dict[str, int]) -> bytes:
    """构造简单字体的 ToUnicode CMap 字节流。

    Args:
        char_to_code: 字符到单字节编码的映射。

    Returns:
        CMap 流字节。
    """
    lines: list[str] = [
        "/CIDInit /ProcSet findresource begin",
        "12 dict begin",
        "begincmap",
        (
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) "
            "/Supplement 0 >> def"
        ),
        "/CMapName /Adobe-Identity-UCS def",
        "/CMapType 2 def",
        "1 begincodespacerange",
        "<00> <FF>",
        "endcodespacerange",
    ]
    entries = sorted(
        ((code, char) for char, code in char_to_code.items()),
        key=lambda item: item[0],
    )
    for start in range(0, len(entries), _BFCHAR_CHUNK):
        chunk = entries[start : start + _BFCHAR_CHUNK]
        lines.append(f"{len(chunk)} beginbfchar")
        for code, char in chunk:
            unicode_hex = char.encode("utf-16-be").hex().upper()
            lines.append(f"<{code:02X}> <{unicode_hex}>")
        lines.append("endbfchar")
    lines.extend(
        [
            "endcmap",
            "CMapName currentdict /CMap defineresource pop",
            "end",
            "end",
        ]
    )
    return "\n".join(lines).encode("ascii")


def _render_page(
    page: PageSpec,
) -> tuple[bytes, bytes | None]:
    """渲染单页内容流与可选 ToUnicode CMap。

    Args:
        page: 页面规格。

    Returns:
        元组 ``(content_bytes, cmap_bytes)``；无自定义字体时第二项为
        None。

    Raises:
        ValueError: 自定义字体所需的不同字符数超过 255。
    """
    custom_chars: set[str] = set()
    for op in page.ops:
        if _uses_custom_font(op.text):
            custom_chars.update(op.text)
    char_to_code: dict[str, int] = {}
    for index, char in enumerate(sorted(custom_chars), start=1):
        if index > 255:
            raise ValueError("自定义字体的不同字符数超过 255")
        char_to_code[char] = index
    cmap_bytes = _build_tounicode_cmap(char_to_code) if char_to_code else None

    content_lines: list[bytes] = []
    for op in page.ops:
        if _uses_custom_font(op.text):
            font_name = b"F2"
            data = bytes(char_to_code[char] for char in op.text)
        else:
            font_name = b"F1"
            data = op.text.encode("latin-1")
        literal = _escape_literal(data)
        prefix = (
            b"BT /"
            + font_name
            + f" {op.font_size:g} Tf {op.x:g} {op.y:g} Td (".encode("ascii")
        )
        content_lines.append(prefix + literal + b") Tj ET")
    return b"\n".join(content_lines), cmap_bytes


def _stream_object(data: bytes) -> bytes:
    """把字节数据包装为 PDF 流对象体。

    Args:
        data: 流数据。

    Returns:
        完整的流对象体（不含 obj/endobj 外壳）。
    """
    header = f"<< /Length {len(data)} >>\nstream\n".encode("ascii")
    return header + data + b"\nendstream"


def build_pdf(pages: Sequence[PageSpec]) -> bytes:
    """按对象表与 xref 拼接生成 PDF 字节流。

    Args:
        pages: 页面规格序列，至少一页。

    Returns:
        完整的 PDF 文件字节。

    Raises:
        ValueError: ``pages`` 为空。
    """
    page_list = list(pages)
    if not page_list:
        raise ValueError("至少需要一页")

    rendered = [_render_page(page) for page in page_list]
    objects: dict[int, bytes] = {}
    next_id = 3
    page_entries: list[tuple[int, PageSpec, bytes, bytes | None]] = []
    for page, (content_bytes, cmap_bytes) in zip(
        page_list, rendered, strict=True
    ):
        page_id = next_id
        content_id = next_id + 1
        f1_id = next_id + 2
        next_id += 3
        f2_id: int | None = None
        cmap_id: int | None = None
        if cmap_bytes is not None:
            f2_id = next_id
            cmap_id = next_id + 1
            next_id += 2
        page_entries.append((page_id, page, content_bytes, cmap_bytes))
        objects[page_id] = b""
        objects[content_id] = _stream_object(content_bytes)
        objects[f1_id] = (
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
            b"/Encoding /WinAnsiEncoding >>"
        )
        resources = f"<< /F1 {f1_id} 0 R".encode("ascii")
        if f2_id is not None and cmap_id is not None:
            resources += f" /F2 {f2_id} 0 R".encode("ascii")
            objects[f2_id] = (
                "<< /Type /Font /Subtype /Type1 "
                "/BaseFont /Helvetica /Encoding /WinAnsiEncoding "
                f"/ToUnicode {cmap_id} 0 R >>"
            ).encode("ascii")
            assert cmap_bytes is not None
            objects[cmap_id] = _stream_object(cmap_bytes)
        resources += b" >>"
        mediabox = f"[0 0 {page.width:g} {page.height:g}]".encode("ascii")
        objects[page_id] = (
            b"<< /Type /Page /Parent 2 0 R /MediaBox "
            + mediabox
            + b" /Resources << /Font "
            + resources
            + b" >> /Contents "
            + f"{content_id} 0 R >>".encode("ascii")
        )

    kids = b" ".join(
        f"{page_id} 0 R".encode("ascii") for page_id, _, _, _ in page_entries
    )
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[2] = (
        b"<< /Type /Pages /Kids ["
        + kids
        + b"] /Count "
        + str(len(page_entries)).encode("ascii")
        + b" >>"
    )

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}
    max_id = max(objects)
    for obj_id in range(1, max_id + 1):
        offsets[obj_id] = len(out)
        out.extend(f"{obj_id} 0 obj\n".encode("ascii"))
        out.extend(objects[obj_id])
        out.extend(b"\nendobj\n")
    startxref = len(out)
    out.extend(f"xref\n0 {max_id + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for obj_id in range(1, max_id + 1):
        out.extend(f"{offsets[obj_id]:010d} 00000 n \n".encode("ascii"))
    out.extend(
        (
            f"trailer\n<< /Size {max_id + 1} /Root 1 0 R >>\n"
            f"startxref\n{startxref}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(out)


def single_column_pdf() -> bytes:
    """单页单栏、自上而下三行文本的 PDF。"""
    return build_pdf(
        [
            PageSpec(
                ops=(
                    TextOp(72, 720, "First line of the single column page."),
                    TextOp(72, 704, "Second line follows after the first."),
                    TextOp(72, 688, "Third line ends the page content."),
                )
            )
        ]
    )


def two_column_pdf() -> bytes:
    """单页双栏 PDF：跨栏标题在上，左右两栏各四行且同一 y 对齐。"""
    ops: list[TextOp] = [
        TextOp(
            72,
            750,
            "A Wide Title Spanning Both Columns Across The Page",
            font_size=14,
        )
    ]
    left_lines = (
        "Left column alpha line one.",
        "Left column alpha line two.",
        "Left column alpha line three.",
        "Left column alpha line four.",
    )
    right_lines = (
        "Right column beta line one.",
        "Right column beta line two.",
        "Right column beta line three.",
        "Right column beta line four.",
    )
    for index, (left, right) in enumerate(
        zip(left_lines, right_lines, strict=True)
    ):
        y = 720 - index * 16
        ops.append(TextOp(72, y, left))
        ops.append(TextOp(340, y, right))
    return build_pdf([PageSpec(ops=tuple(ops))])


def multi_page_pdf() -> bytes:
    """两页均有充足文本的多页 PDF。"""
    return build_pdf(
        [
            PageSpec(
                ops=(
                    TextOp(72, 720, "Page one first line enough text."),
                    TextOp(72, 704, "Page one second line here."),
                )
            ),
            PageSpec(
                ops=(
                    TextOp(72, 720, "Page two first line enough text."),
                    TextOp(72, 704, "Page two second line here."),
                )
            ),
        ]
    )


def no_text_pdf() -> bytes:
    """单页无文本层（模拟扫描件）的 PDF。"""
    return build_pdf([PageSpec()])


def text_and_blank_pdf() -> bytes:
    """第一页有文本、第二页无文本层的 PDF。"""
    return build_pdf(
        [
            PageSpec(
                ops=(
                    TextOp(72, 720, "First page has enough text."),
                    TextOp(72, 704, "Second line of the first page."),
                )
            ),
            PageSpec(),
        ]
    )


def garbled_pdf() -> bytes:
    r"""单页含大量替换字符 ``\ufffd`` 的乱码 PDF。"""
    return build_pdf(
        [
            PageSpec(
                ops=(
                    TextOp(72, 720, "\ufffd" * 30 + " abcdef"),
                    TextOp(72, 704, "\ufffd" * 30 + " ghijkl"),
                )
            )
        ]
    )


def unicode_pdf() -> bytes:
    """单页含中文文本的 PDF。"""
    return build_pdf(
        [
            PageSpec(
                ops=(
                    TextOp(
                        72,
                        720,
                        "中文文本应当保留：第一行包含足够多的汉字。",
                    ),
                    TextOp(
                        72,
                        704,
                        "第二行中文内容同样需要被完整抽取。",
                    ),
                )
            )
        ]
    )


def broken_pdf() -> bytes:
    """损坏的 PDF 字节（无法解析）。"""
    return b"%PDF-1.4\nthis is not a valid pdf file\n%%EOF\n"


def build_raster_image_pdf(
    *,
    page_count: int = 1,
    image_width: int = 120,
    image_height: int = 90,
) -> bytes:
    """构造含图像 XObject 的光栅页 PDF（纯标准库 FlateDecode RGB）。

    每页放置同一张渐变 RGB 图像 XObject（``/Filter /FlateDecode``），
    页面无文本层与矢量路径，用于光栅候选页判定与渲染测试。

    Args:
        page_count: 页数（至少 1 页）。
        image_width: 图像宽度（像素，>0）。
        image_height: 图像高度（像素，>0）。

    Returns:
        完整 PDF 文件字节。

    Raises:
        ValueError: 页数或图像尺寸非正。
    """
    import zlib

    if page_count <= 0:
        raise ValueError("page_count 必须为正")
    if image_width <= 0 or image_height <= 0:
        raise ValueError("图像尺寸必须为正")
    pixels = bytearray()
    for y in range(image_height):
        for x in range(image_width):
            pixels.extend(
                (
                    (x * 255) // max(1, image_width - 1),
                    (y * 255) // max(1, image_height - 1),
                    ((x + y) * 255) // max(1, image_width + image_height - 2),
                )
            )
    image_data = zlib.compress(bytes(pixels), 6)
    objects: dict[int, bytes] = {}
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    page_ids: list[int] = []
    next_id = 3
    image_id = 3 + 2 * page_count
    for _ in range(page_count):
        page_id = next_id
        content_id = next_id + 1
        next_id += 2
        page_ids.append(page_id)
        draw = (
            f"q {PAGE_WIDTH:g} 0 0 {PAGE_HEIGHT:g} 0 0 cm /Im1 Do Q\n"
        ).encode("ascii")
        content = (
            f"<< /Length {len(draw)} >>\nstream\n".encode("ascii")
            + draw
            + b"endstream"
        )
        objects[content_id] = content
        objects[page_id] = (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 "
            + f"{PAGE_WIDTH:g} {PAGE_HEIGHT:g}".encode("ascii")
            + b"] /Resources << /XObject << /Im1 "
            + f"{image_id} 0 R >> >> /Contents {content_id} 0 R >>".encode(
                "ascii"
            )
        )
    objects[image_id] = (
        b"<< /Type /XObject /Subtype /Image /Width "
        + str(image_width).encode("ascii")
        + b" /Height "
        + str(image_height).encode("ascii")
        + b" /ColorSpace /DeviceRGB /BitsPerComponent 8 "
        b"/Filter /FlateDecode /Length "
        + str(len(image_data)).encode("ascii")
        + b" >>\nstream\n"
        + image_data
        + b"\nendstream"
    )
    kids = b" ".join(f"{page_id} 0 R".encode("ascii") for page_id in page_ids)
    objects[2] = (
        b"<< /Type /Pages /Kids ["
        + kids
        + b"] /Count "
        + str(page_count).encode("ascii")
        + b" >>"
    )
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}
    max_id = max(objects)
    for obj_id in range(1, max_id + 1):
        offsets[obj_id] = len(out)
        out.extend(f"{obj_id} 0 obj\n".encode("ascii"))
        out.extend(objects[obj_id])
        out.extend(b"\nendobj\n")
    startxref = len(out)
    out.extend(f"xref\n0 {max_id + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for obj_id in range(1, max_id + 1):
        out.extend(f"{offsets[obj_id]:010d} 00000 n \n".encode("ascii"))
    out.extend(
        (
            f"trailer\n<< /Size {max_id + 1} /Root 1 0 R >>\n"
            f"startxref\n{startxref}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(out)


def raster_image_pdf(page_count: int = 1) -> bytes:
    """返回含图像 XObject 的单/多页光栅 PDF。

    Args:
        page_count: 页数。

    Returns:
        PDF 文件字节。
    """
    return build_raster_image_pdf(page_count=page_count)
