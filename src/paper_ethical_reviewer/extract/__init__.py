"""PDF 文本抽取子包：本地直提、云端 OCR 适配器、缓存与编排入口。"""

from paper_ethical_reviewer.extract.base import (
    ExtractionError,
    ExtractionResult,
    Extractor,
)
from paper_ethical_reviewer.extract.mineru_api import MinerUApiExtractor
from paper_ethical_reviewer.extract.paddleocr_api import PaddleOcrApiExtractor
from paper_ethical_reviewer.extract.service import (
    ExtractOutcome,
    extract_pdf,
)

__all__ = [
    "ExtractOutcome",
    "ExtractionError",
    "ExtractionResult",
    "Extractor",
    "MinerUApiExtractor",
    "PaddleOcrApiExtractor",
    "extract_pdf",
]
