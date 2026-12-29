r"""MinerU.net 精准解析 API 适配器（v4，Bearer token）。

流程（字段依据官方 v4 文档 https://mineru.net/apiManage/docs）：

1. ``POST {base}/file-urls/batch`` 申请上传链接（单批 1 个文件）；
2. 向返回的预签名 URL ``PUT`` 文件字节；
3. 轮询 ``GET {base}/extract-results/batch/{batch_id}`` 直至
   ``state == "done"``，失败状态为 ``"failed"``；
4. 下载 ``full_zip_url``，取 ``full.md``；若 zip 含
   ``content_list.json``（元素含 ``page_idx``、``type`` 等），按页重建带
   ``<!-- page: N -->`` 锚点的 Markdown，结构无法识别时回退 ``full.md``
   并追加告警 ``"page anchors unavailable"``。

限制与拆分：MinerU 单文件上限 200 页 / 200MB。用 pypdfium2 读取页数，
超过 ``max_pages_per_request`` 或文件超过 200MB 时在临时目录按页拆成
若干子 PDF 分别提交，合并时把各段页码锚点按起始页偏移重编号。
"""

from __future__ import annotations

import io
import json
import tempfile
import time
import uuid
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pypdfium2 as pdfium

from paper_ethical_reviewer.extract.base import (
    ExtractionError,
    ExtractionResult,
)

MINERU_API_BASE = "https://mineru.net/api/v4"
MINERU_MODEL_VERSION = "vlm"
MINERU_LANGUAGE = "ch"
MAX_FILE_BYTES = 200 * 1024 * 1024

_PAGE_ANCHOR_TEMPLATE = "<!-- page: {page} -->"
_WARN_NO_ANCHORS = "page anchors unavailable"
_ERROR_BODY_LIMIT = 300
_ZIP_FULL_MD = "full.md"
_ZIP_CONTENT_LIST_SUFFIX = "content_list.json"
_SKIP_TYPES = frozenset({"page_number", "header", "footer", "discarded"})
_TEXT_TYPES = frozenset(
    {
        "text",
        "list",
        "code",
        "ref_text",
        "image_caption",
        "table_caption",
        "table_footnote",
        "image_footnote",
        "page_footnote",
        "phoneme",
    }
)


def _count_pages(pdf_path: Path) -> int:
    """用 pypdfium2 读取 PDF 页数。

    Args:
        pdf_path: PDF 路径。

    Returns:
        PDF 总页数。

    Raises:
        ExtractionError: PDF 无法打开或解析。
    """
    try:
        document = pdfium.PdfDocument(str(pdf_path))
    except Exception as exc:
        raise ExtractionError(f"mineru-api: 无法打开 PDF: {exc}") from exc
    try:
        return len(document)
    finally:
        document.close()


def _render_item(item: dict[str, Any]) -> str | None:
    """把单条 content_list 元素渲染为 Markdown 片段。

    Args:
        item: content_list 中的元素字典。

    Returns:
        渲染后的 Markdown 片段（跳过项返回空串）；结构无法识别时返回
        None，调用方应回退到 ``full.md``。
    """
    item_type = item.get("type")
    if not isinstance(item_type, str):
        return None
    if item_type in _SKIP_TYPES:
        return ""
    if item_type == "title":
        text = item.get("text")
        if not isinstance(text, str):
            return None
        level = item.get("text_level")
        if not isinstance(level, int) or isinstance(level, bool) or level < 1:
            level = 1
        level = min(level, 6)
        return f"{'#' * level} {text}"
    if item_type == "equation":
        text = item.get("text")
        if not isinstance(text, str):
            return None
        return f"$$\n{text}\n$$"
    if item_type == "table":
        body = item.get("table_body")
        return body if isinstance(body, str) else None
    if item_type == "image":
        img_path = item.get("img_path")
        return f"![]({img_path})" if isinstance(img_path, str) else None
    if item_type in _TEXT_TYPES:
        text = item.get("text")
        return text if isinstance(text, str) else None
    return None


def _render_content_list(
    items: list[Any],
    page_count: int,
    page_offset: int,
) -> str | None:
    """按 ``page_idx`` 把 content_list 重建为带页码锚点的 Markdown。

    Args:
        items: ``content_list.json`` 解析后的列表。
        page_count: 该 PDF（分片）的总页数。
        page_offset: 页码偏移（分片起始页之前已覆盖的页数）。

    Returns:
        锚点页码为 ``page_offset + page_idx + 1`` 的 Markdown；任一元素
        结构无法识别或缺少 ``page_idx`` 时返回 None。
    """
    max_idx = page_count - 1
    for item in items:
        if not isinstance(item, dict):
            return None
        page_idx = item.get("page_idx")
        if (
            not isinstance(page_idx, int)
            or isinstance(page_idx, bool)
            or page_idx < 0
        ):
            return None
        max_idx = max(max_idx, page_idx)
    pages: dict[int, list[str]] = {index: [] for index in range(max_idx + 1)}
    for item in items:
        rendered = _render_item(item)
        if rendered is None:
            return None
        if rendered:
            pages[item["page_idx"]].append(rendered)
    blocks: list[str] = []
    for index in range(max_idx + 1):
        anchor = _PAGE_ANCHOR_TEMPLATE.format(
            page=page_offset + index + 1,
        )
        body = "\n\n".join(pages[index])
        blocks.append(f"{anchor}\n{body}" if body else anchor)
    return "\n\n".join(blocks).strip() or None


def _decode_utf8(data: bytes, context: str) -> str:
    """按 UTF-8 解码字节串。

    Args:
        data: 待解码字节。
        context: 错误消息中的上下文描述。

    Returns:
        解码后的字符串。

    Raises:
        ExtractionError: 字节串不是合法 UTF-8。
    """
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ExtractionError(f"mineru-api: {context} 不是合法 UTF-8") from exc


def _parse_zip(
    zip_bytes: bytes,
    page_count: int,
    page_offset: int,
) -> tuple[str, tuple[str, ...]]:
    """解析 MinerU 结果 zip，返回 Markdown 与告警。

    Args:
        zip_bytes: 结果 zip 原始字节。
        page_count: 该 PDF（分片）总页数。
        page_offset: 页码偏移。

    Returns:
        元组 ``(markdown, warnings)``。

    Raises:
        ExtractionError: zip 损坏、缺少 ``full.md`` 或 Markdown 为空。
    """
    try:
        archive = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise ExtractionError("mineru-api: 结果不是合法 zip 包") from exc
    with archive as zf:
        names = zf.namelist()
        full_md_name: str | None = None
        content_list_name: str | None = None
        for name in names:
            base = name.rsplit("/", 1)[-1]
            if base == _ZIP_FULL_MD and full_md_name is None:
                full_md_name = name
            elif base == _ZIP_CONTENT_LIST_SUFFIX or base.endswith(
                f"_{_ZIP_CONTENT_LIST_SUFFIX}"
            ):
                if (
                    content_list_name is None
                    or base == _ZIP_CONTENT_LIST_SUFFIX
                ):
                    content_list_name = name
        if full_md_name is None:
            raise ExtractionError("mineru-api: 结果 zip 内缺少 full.md")
        full_md = _decode_utf8(
            zf.read(full_md_name),
            _ZIP_FULL_MD,
        )
        if content_list_name is not None:
            try:
                items = json.loads(
                    _decode_utf8(
                        zf.read(content_list_name),
                        _ZIP_CONTENT_LIST_SUFFIX,
                    )
                )
            except json.JSONDecodeError:
                items = None
            if isinstance(items, list):
                rebuilt = _render_content_list(items, page_count, page_offset)
                if rebuilt:
                    return rebuilt, ()
    if not full_md.strip():
        raise ExtractionError("mineru-api: full.md 为空")
    return full_md, (_WARN_NO_ANCHORS,)


class MinerUApiExtractor:
    """MinerU.net 精准解析 API 抽取器。"""

    name = "mineru-api"
    version = "1"

    def __init__(
        self,
        token: str,
        *,
        base_url: str = MINERU_API_BASE,
        transport: httpx.BaseTransport | None = None,
        poll_interval_s: float = 3.0,
        timeout_s: float = 600.0,
        sleep: Callable[[float], None] = time.sleep,
        http_timeout_s: float = 60.0,
        max_pages_per_request: int = 200,
    ) -> None:
        """初始化抽取器。

        Args:
            token: MinerU API Bearer token，不能为空。
            base_url: API 基地址，默认 ``MINERU_API_BASE``。
            transport: 可选 ``httpx`` transport，测试时传入
                MockTransport。
            poll_interval_s: 轮询间隔秒数，必须为正。
            timeout_s: 轮询总超时秒数，非负。
            sleep: 等待函数，测试时注入记录型函数。
            http_timeout_s: 单次 HTTP 请求超时秒数。
            max_pages_per_request: 单次请求最大页数，超过则拆分。

        Raises:
            ValueError: token 为空或数值参数非法。
        """
        if not isinstance(token, str) or not token.strip():
            raise ValueError("MinerU token 不能为空")
        if poll_interval_s <= 0:
            raise ValueError("poll_interval_s 必须为正")
        if timeout_s < 0:
            raise ValueError("timeout_s 不能为负")
        if max_pages_per_request <= 0:
            raise ValueError("max_pages_per_request 必须为正")
        self._token = token.strip()
        self._base_url = base_url.strip().rstrip("/")
        self._transport = transport
        self._poll_interval_s = poll_interval_s
        self._timeout_s = timeout_s
        self._sleep = sleep
        self._http_timeout_s = http_timeout_s
        self._max_pages_per_request = max_pages_per_request

    def _headers(self) -> dict[str, str]:
        """返回带 Bearer 鉴权的请求头。

        Returns:
            请求头字典。
        """
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "*/*",
        }

    def _parse_response(
        self,
        response: httpx.Response,
        context: str,
    ) -> dict[str, Any]:
        """校验 HTTP 状态码与业务码并返回响应字典。

        Args:
            response: HTTP 响应。
            context: 错误消息中的操作描述。

        Returns:
            业务码为 0 的响应字典。

        Raises:
            ExtractionError: HTTP 非 2xx、非 JSON 或业务码非 0。
        """
        if response.status_code < 200 or response.status_code >= 300:
            summary = " ".join(response.text.split())[:_ERROR_BODY_LIMIT]
            raise ExtractionError(
                f"mineru-api: {context} 失败"
                f"（HTTP {response.status_code}）: {summary}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ExtractionError(
                f"mineru-api: {context} 响应不是 JSON"
            ) from exc
        if not isinstance(payload, dict):
            raise ExtractionError(f"mineru-api: {context} 响应格式异常")
        code = payload.get("code")
        if code != 0:
            msg = payload.get("msg")
            raise ExtractionError(
                f"mineru-api: {context} 失败（code={code}）: {msg}"
            )
        return payload

    def _apply_upload_url(
        self,
        client: httpx.Client,
        file_name: str,
    ) -> tuple[str, str]:
        """申请上传链接。

        Args:
            client: httpx 客户端。
            file_name: 待上传文件名。

        Returns:
            元组 ``(batch_id, 预签名上传 URL)``。

        Raises:
            ExtractionError: 响应缺少必要字段。
        """
        payload = {
            "files": [
                {
                    "name": file_name,
                    "is_ocr": True,
                    "data_id": uuid.uuid4().hex,
                }
            ],
            "model_version": MINERU_MODEL_VERSION,
            "enable_formula": True,
            "enable_table": True,
            "language": MINERU_LANGUAGE,
        }
        headers = self._headers()
        headers["Content-Type"] = "application/json"
        response = client.post(
            f"{self._base_url}/file-urls/batch",
            headers=headers,
            json=payload,
        )
        body = self._parse_response(response, "申请上传链接")
        data = body.get("data")
        if not isinstance(data, dict):
            raise ExtractionError("mineru-api: 申请上传链接响应缺少 data")
        batch_id = data.get("batch_id")
        urls = data.get("file_urls")
        if not isinstance(batch_id, str) or not batch_id:
            raise ExtractionError("mineru-api: 响应缺少 batch_id")
        if not isinstance(urls, list) or not urls:
            raise ExtractionError("mineru-api: 响应缺少 file_urls")
        upload_url = urls[0]
        if not isinstance(upload_url, str) or not upload_url:
            raise ExtractionError("mineru-api: file_urls 元素非法")
        return batch_id, upload_url

    def _upload(
        self,
        client: httpx.Client,
        upload_url: str,
        pdf_bytes: bytes,
    ) -> None:
        """向预签名 URL 上传文件字节。

        Args:
            client: httpx 客户端。
            upload_url: 预签名上传 URL。
            pdf_bytes: PDF 原始字节。

        Raises:
            ExtractionError: HTTP 状态非 2xx。
        """
        response = client.put(upload_url, content=pdf_bytes)
        if response.status_code < 200 or response.status_code >= 300:
            summary = " ".join(response.text.split())[:_ERROR_BODY_LIMIT]
            raise ExtractionError(
                f"mineru-api: 文件上传失败"
                f"（HTTP {response.status_code}）: {summary}"
            )

    def _poll_entry(
        self,
        client: httpx.Client,
        batch_id: str,
        file_name: str,
    ) -> dict[str, Any]:
        """查询一次批量任务状态并取出对应文件条目。

        Args:
            client: httpx 客户端。
            batch_id: 批量任务 ID。
            file_name: 提交时的文件名，优先匹配该条目。

        Returns:
            该文件的 ``extract_result`` 条目字典。

        Raises:
            ExtractionError: 响应缺少条目或条目格式异常。
        """
        response = client.get(
            f"{self._base_url}/extract-results/batch/{batch_id}",
            headers=self._headers(),
        )
        body = self._parse_response(response, "查询任务状态")
        data = body.get("data")
        if not isinstance(data, dict):
            raise ExtractionError("mineru-api: 查询响应缺少 data")
        results = data.get("extract_result")
        if not isinstance(results, list) or not results:
            raise ExtractionError("mineru-api: 查询响应缺少 extract_result")
        entry: Any = results[0]
        for candidate in results:
            if isinstance(candidate, dict) and (
                candidate.get("file_name") == file_name
            ):
                entry = candidate
                break
        if not isinstance(entry, dict):
            raise ExtractionError("mineru-api: extract_result 条目格式异常")
        return entry

    def _wait_for_zip_url(
        self,
        client: httpx.Client,
        batch_id: str,
        file_name: str,
    ) -> str:
        """轮询任务直至完成并返回结果 zip 的下载地址。

        Args:
            client: httpx 客户端。
            batch_id: 批量任务 ID。
            file_name: 提交时的文件名。

        Returns:
            结果 zip 的下载 URL。

        Raises:
            ExtractionError: 任务失败、响应异常或轮询超时。
        """
        waited = 0.0
        while True:
            entry = self._poll_entry(client, batch_id, file_name)
            state = entry.get("state")
            if state == "done":
                zip_url = entry.get("full_zip_url")
                if not isinstance(zip_url, str) or not zip_url:
                    raise ExtractionError(
                        "mineru-api: 任务完成但响应缺少 full_zip_url"
                    )
                return zip_url
            if state == "failed":
                err_msg = entry.get("err_msg") or "未知错误"
                raise ExtractionError(f"mineru-api: 解析任务失败: {err_msg}")
            if waited + self._poll_interval_s > self._timeout_s:
                raise ExtractionError(
                    f"mineru-api: 轮询超时（>{self._timeout_s:g}s）"
                )
            self._sleep(self._poll_interval_s)
            waited += self._poll_interval_s

    def _download_zip(
        self,
        client: httpx.Client,
        zip_url: str,
    ) -> bytes:
        """下载结果 zip 字节。

        Args:
            client: httpx 客户端。
            zip_url: 结果 zip 地址。

        Returns:
            zip 原始字节。

        Raises:
            ExtractionError: HTTP 非 2xx。
        """
        response = client.get(zip_url)
        if response.status_code < 200 or response.status_code >= 300:
            raise ExtractionError(
                f"mineru-api: 下载结果失败（HTTP {response.status_code}）"
            )
        return response.content

    def _extract_part(
        self,
        client: httpx.Client,
        pdf_bytes: bytes,
        file_name: str,
        page_count: int,
        page_offset: int,
    ) -> tuple[str, tuple[str, ...]]:
        """提交单份 PDF（或分片）并返回 Markdown 与告警。

        Args:
            client: httpx 客户端。
            pdf_bytes: PDF 字节。
            file_name: 上传文件名。
            page_count: 该份 PDF 页数。
            page_offset: 页码偏移。

        Returns:
            元组 ``(markdown, warnings)``。
        """
        batch_id, upload_url = self._apply_upload_url(client, file_name)
        self._upload(client, upload_url, pdf_bytes)
        zip_url = self._wait_for_zip_url(client, batch_id, file_name)
        zip_bytes = self._download_zip(client, zip_url)
        return _parse_zip(zip_bytes, page_count, page_offset)

    def _split_pdf(
        self,
        pdf_path: Path,
        total_pages: int,
        tmp_dir: Path,
    ) -> list[tuple[Path, int, int]]:
        """按页把 PDF 拆成若干子 PDF。

        Args:
            pdf_path: 原 PDF 路径。
            total_pages: 原 PDF 总页数。
            tmp_dir: 子 PDF 输出目录。

        Returns:
            列表元素为 ``(子 PDF 路径, 起始页索引, 页数)``。

        Raises:
            ExtractionError: 拆分失败。
        """
        chunk = min(self._max_pages_per_request, total_pages)
        try:
            source = pdfium.PdfDocument(str(pdf_path))
        except Exception as exc:
            raise ExtractionError(f"mineru-api: 无法打开 PDF: {exc}") from exc
        parts: list[tuple[Path, int, int]] = []
        try:
            for start in range(0, total_pages, chunk):
                end = min(start + chunk, total_pages)
                sub = pdfium.PdfDocument.new()
                try:
                    sub.import_pages(source, pages=list(range(start, end)))
                    part_path = tmp_dir / f"part-{len(parts) + 1}.pdf"
                    sub.save(str(part_path))
                finally:
                    sub.close()
                parts.append((part_path, start, end - start))
        except Exception as exc:
            raise ExtractionError(f"mineru-api: PDF 拆分失败: {exc}") from exc
        finally:
            source.close()
        return parts

    def _extract_with_client(
        self,
        client: httpx.Client,
        pdf_path: Path,
        pdf_bytes: bytes,
        total_pages: int,
    ) -> ExtractionResult:
        """在已创建的 HTTP 客户端上完成抽取。

        Args:
            client: httpx 客户端。
            pdf_path: PDF 路径。
            pdf_bytes: PDF 原始字节。
            total_pages: PDF 总页数。

        Returns:
            抽取结果。

        Raises:
            ExtractionError: 任一请求或解析失败。
        """
        needs_split = (
            total_pages > self._max_pages_per_request
            or len(pdf_bytes) > MAX_FILE_BYTES
        )
        if not needs_split:
            markdown, warnings = self._extract_part(
                client,
                pdf_bytes,
                pdf_path.name,
                total_pages,
                page_offset=0,
            )
            return ExtractionResult(
                markdown=markdown,
                pages=total_pages,
                backend=self.name,
                backend_version=self.version,
                quality_ok=True,
                warnings=warnings,
            )
        if total_pages <= 1:
            raise ExtractionError(
                f"mineru-api: 单页 PDF 超过 {MAX_FILE_BYTES} 字节上限"
            )
        with tempfile.TemporaryDirectory(prefix="mineru-split-") as tmp:
            parts = self._split_pdf(pdf_path, total_pages, Path(tmp))
            markdowns: list[str] = []
            warnings: list[str] = [
                f"split_pdf: {total_pages} pages into {len(parts)} parts"
            ]
            for part_path, start, part_pages in parts:
                part_markdown, part_warnings = self._extract_part(
                    client,
                    part_path.read_bytes(),
                    part_path.name,
                    part_pages,
                    page_offset=start,
                )
                markdowns.append(part_markdown)
                for warning in part_warnings:
                    if warning not in warnings:
                        warnings.append(warning)
        markdown = "\n\n".join(markdowns)
        return ExtractionResult(
            markdown=markdown,
            pages=total_pages,
            backend=self.name,
            backend_version=self.version,
            quality_ok=True,
            warnings=tuple(warnings),
        )

    def extract(self, pdf_path: Path) -> ExtractionResult:
        """抽取指定 PDF 的文本。

        Args:
            pdf_path: 待抽取的 PDF 路径。

        Returns:
            带页码锚点或告警的抽取结果，``backend`` 为 ``"mineru-api"``。

        Raises:
            ValueError: token 为空（构造时已校验）。
            ExtractionError: 读取、网络、任务失败、超时或解析错误。
        """
        path = Path(pdf_path)
        try:
            pdf_bytes = path.read_bytes()
        except OSError as exc:
            raise ExtractionError(f"mineru-api: 读取 PDF 失败: {exc}") from exc
        total_pages = _count_pages(path)
        try:
            with httpx.Client(
                transport=self._transport,
                timeout=self._http_timeout_s,
            ) as client:
                return self._extract_with_client(
                    client,
                    path,
                    pdf_bytes,
                    total_pages,
                )
        except httpx.HTTPError as exc:
            raise ExtractionError(f"mineru-api: 网络请求失败: {exc}") from exc
