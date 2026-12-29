"""文本抽取的公共数据模型、异常与抽取器协议。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class ExtractionError(RuntimeError):
    """PDF 无法打开、加密、损坏或文本抽取失败。"""


@dataclass(frozen=True)
class ExtractionResult:
    """单份 PDF 的文本抽取结果。

    Attributes:
        markdown: 带页码锚点的 Markdown 文本。
        pages: PDF 总页数。
        backend: 后端名，``"pypdfium2"``、``"mineru-api"`` 或
            ``"paddleocr-api"``。
        backend_version: 对应抽取器的 version 字符串。
        quality_ok: 本地文本层质量结论；云端结果恒为 True。
        warnings: 告警信息元组，如 ``"low_text_pages: 2,3"``。
    """

    markdown: str
    pages: int
    backend: str
    backend_version: str
    quality_ok: bool = True
    warnings: tuple[str, ...] = ()


class Extractor(Protocol):
    """文本抽取后端需满足的结构化接口协议。"""

    name: str
    version: str

    def extract(self, pdf_path: Path) -> ExtractionResult:
        """抽取指定 PDF 的文本。

        Args:
            pdf_path: 待抽取的 PDF 文件路径。

        Returns:
            包含 Markdown、页数与后端信息的抽取结果。

        Raises:
            ExtractionError: PDF 无法抽取或文本层不合格等错误。
        """
        ...
