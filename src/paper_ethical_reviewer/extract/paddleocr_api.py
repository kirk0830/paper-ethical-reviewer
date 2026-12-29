r"""PaddleOCR 官方云 API 适配器（AI Studio 异步任务，Bearer token）。

接口依据官方《异步 API 使用文档》（https://ai.baidu.com/ai-doc/AISTUDIO/fml7mozw5，
更新 2026-12-03）与《API 配额规则和错误码说明》：

- 完整 job 地址默认
  ``https://paddleocr.aistudio-app.com/api/v2/ocr/jobs``，可用构造参数
  ``job_url`` 或环境变量 ``PADDLE_OCR_URL`` 覆盖；
- ``POST {job_url}``（multipart/form-data：``model``、
  ``optionalPayload``（JSON 字符串）、``file``），响应
  ``data.jobId``；模型默认 ``PaddleOCR-VL-1.8``，可用构造参数
  ``model`` 或环境变量 ``PADDLE_OCR_MODEL`` 覆盖；
- ``GET {job_url}/{jobId}``，``data.state`` 取
  ``pending`` / ``running`` / ``done`` / ``failed``，完成后
  ``data.resultUrl`` 含 ``jsonUrl`` 与 ``markdownUrl``；
- 下载 ``jsonUrl``（JSONL，每行 ``{"result": {"layoutParsingResults":
  [{"markdown": {"text": ...}}, ...]}}``），逐页重建 ``<!-- page: N -->``
  锚点；``jsonUrl`` 缺失或结构无法识别时回退 ``markdownUrl`` 并追加告警
  ``"page anchors unavailable"``。

配额与限制：每模型每日 20000 页、本地文件 ≤50MB、单文件建议 ≤1000 页。
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pypdfium2 as pdfium

from paper_ethical_reviewer.extract.base import (
    ExtractionError,
    ExtractionResult,
)

PADDLEOCR_DEFAULT_JOB_URL = "https://paddleocr.aistudio-app.com/api/v2/ocr/jobs"
PADDLEOCR_DEFAULT_MODEL = "PaddleOCR-VL-1.8"
PADDLEOCR_OPTIONAL_PAYLOAD: dict[str, Any] = {
    "useDocOrientationClassify": False,
    "useDocUnwarping": False,
    "useChartRecognition": False,
}

_PAGE_ANCHOR_TEMPLATE = "<!-- page: {page} -->"
_WARN_NO_ANCHORS = "page anchors unavailable"
_ERROR_BODY_LIMIT = 300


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
        raise ExtractionError(f"paddleocr-api: 无法打开 PDF: {exc}") from exc
    try:
        return len(document)
    finally:
        document.close()


def _parse_jsonl_pages(text: str) -> list[str] | None:
    """解析 JSONL 结果，返回逐页 Markdown 文本列表。

    Args:
        text: ``jsonUrl`` 下载得到的 JSONL 文本。

    Returns:
        每页 Markdown 字符串列表；任一非空行结构无法识别时返回 None。
    """
    pages: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            return None
        if not isinstance(record, dict):
            return None
        result = record.get("result")
        if not isinstance(result, dict):
            return None
        entries = result.get("layoutParsingResults")
        if not isinstance(entries, list):
            return None
        for entry in entries:
            if not isinstance(entry, dict):
                return None
            markdown = entry.get("markdown")
            if not isinstance(markdown, dict):
                return None
            page_text = markdown.get("text")
            if not isinstance(page_text, str):
                return None
            pages.append(page_text)
    return pages or None


def _build_anchored_markdown(pages: list[str]) -> str:
    """把逐页 Markdown 拼接为带页码锚点的文档。

    Args:
        pages: 每页 Markdown 文本列表。

    Returns:
        带 ``<!-- page: N -->`` 锚点（N 从 1 开始）的 Markdown。
    """
    blocks: list[str] = []
    for index, text in enumerate(pages, start=1):
        anchor = _PAGE_ANCHOR_TEMPLATE.format(page=index)
        body = text.strip()
        blocks.append(f"{anchor}\n{body}" if body else anchor)
    return "\n\n".join(blocks).strip()


def _resolve_setting(
    explicit: str | None,
    env_var: str,
    default: str,
) -> str:
    """按“显式参数 > 环境变量 > 默认值”解析设置。

    Args:
        explicit: 显式传入的参数值或 None。
        env_var: 环境变量名。
        default: 常量默认值。

    Returns:
        去空白后的生效值。
    """
    if explicit is not None and explicit.strip():
        return explicit.strip()
    env_value = os.environ.get(env_var, "").strip()
    if env_value:
        return env_value
    return default


class PaddleOcrApiExtractor:
    """PaddleOCR 官方云 API 抽取器。"""

    name = "paddleocr-api"
    version = "1"

    def __init__(
        self,
        api_key: str,
        *,
        job_url: str | None = None,
        model: str | None = None,
        transport: httpx.BaseTransport | None = None,
        poll_interval_s: float = 3.0,
        timeout_s: float = 600.0,
        sleep: Callable[[float], None] = time.sleep,
        http_timeout_s: float = 60.0,
    ) -> None:
        """初始化抽取器。

        Args:
            api_key: AI Studio 访问令牌（PADDLE_OCR_API），不能为空。
            job_url: 完整 job 地址；None 或空白时依次取环境变量
                ``PADDLE_OCR_URL`` 与 ``PADDLEOCR_DEFAULT_JOB_URL``。
            model: 模型名；None 或空白时依次取环境变量
                ``PADDLE_OCR_MODEL`` 与 ``PADDLEOCR_DEFAULT_MODEL``。
            transport: 可选 ``httpx`` transport，测试时传入
                MockTransport。
            poll_interval_s: 轮询间隔秒数，必须为正。
            timeout_s: 轮询总超时秒数，非负。
            sleep: 等待函数，测试时注入记录型函数。
            http_timeout_s: 单次 HTTP 请求超时秒数。

        Raises:
            ValueError: api_key 为空或数值参数非法。
        """
        if not isinstance(api_key, str) or not api_key.strip():
            raise ValueError("PaddleOCR api_key 不能为空")
        if poll_interval_s <= 0:
            raise ValueError("poll_interval_s 必须为正")
        if timeout_s < 0:
            raise ValueError("timeout_s 不能为负")
        self._api_key = api_key.strip()
        self._job_url = _resolve_setting(
            job_url, "PADDLE_OCR_URL", PADDLEOCR_DEFAULT_JOB_URL
        ).rstrip("/")
        self._model = _resolve_setting(
            model, "PADDLE_OCR_MODEL", PADDLEOCR_DEFAULT_MODEL
        )
        self._transport = transport
        self._poll_interval_s = poll_interval_s
        self._timeout_s = timeout_s
        self._sleep = sleep
        self._http_timeout_s = http_timeout_s

    def _jobs_url(self) -> str:
        """返回任务提交/查询的 URL。

        Returns:
            解析后的完整 job 地址。
        """
        return self._job_url

    def _headers(self) -> dict[str, str]:
        """返回带 Bearer 鉴权的请求头。

        Returns:
            请求头字典。
        """
        return {"Authorization": f"Bearer {self._api_key}"}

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
                f"paddleocr-api: {context} 失败"
                f"（HTTP {response.status_code}）: {summary}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ExtractionError(
                f"paddleocr-api: {context} 响应不是 JSON"
            ) from exc
        if not isinstance(payload, dict):
            raise ExtractionError(f"paddleocr-api: {context} 响应格式异常")
        code = payload.get("code")
        if code != 0:
            msg = payload.get("msg")
            raise ExtractionError(
                f"paddleocr-api: {context} 失败（code={code}）: {msg}"
            )
        return payload

    def _submit_job(
        self,
        client: httpx.Client,
        pdf_path: Path,
        pdf_bytes: bytes,
    ) -> str:
        """提交文档解析任务并返回 jobId。

        Args:
            client: httpx 客户端。
            pdf_path: PDF 路径（用于文件名）。
            pdf_bytes: PDF 原始字节。

        Returns:
            任务 ID 字符串。

        Raises:
            ExtractionError: HTTP 或响应格式异常、缺少 jobId。
        """
        response = client.post(
            self._jobs_url(),
            headers=self._headers(),
            data={
                "model": self._model,
                "optionalPayload": json.dumps(
                    PADDLEOCR_OPTIONAL_PAYLOAD,
                    ensure_ascii=False,
                ),
            },
            files={
                "file": (pdf_path.name, pdf_bytes, "application/pdf"),
            },
        )
        body = self._parse_response(response, "提交解析任务")
        data = body.get("data")
        if not isinstance(data, dict):
            raise ExtractionError("paddleocr-api: 提交响应缺少 data")
        job_id = data.get("jobId")
        if not isinstance(job_id, str) or not job_id:
            raise ExtractionError("paddleocr-api: 提交响应缺少 jobId")
        return job_id

    def _wait_for_result_url(
        self,
        client: httpx.Client,
        job_id: str,
    ) -> dict[str, Any]:
        """轮询任务直至完成并返回 ``data.resultUrl`` 字典。

        Args:
            client: httpx 客户端。
            job_id: 任务 ID。

        Returns:
            含 ``jsonUrl`` / ``markdownUrl`` 的结果地址字典。

        Raises:
            ExtractionError: 任务失败、响应异常或轮询超时。
        """
        waited = 0.0
        while True:
            response = client.get(
                f"{self._jobs_url()}/{job_id}",
                headers=self._headers(),
            )
            body = self._parse_response(response, "查询任务状态")
            data = body.get("data")
            if not isinstance(data, dict):
                raise ExtractionError("paddleocr-api: 查询响应缺少 data")
            state = data.get("state")
            if state == "done":
                result_url = data.get("resultUrl")
                if not isinstance(result_url, dict):
                    raise ExtractionError(
                        "paddleocr-api: 任务完成但响应缺少 resultUrl"
                    )
                return result_url
            if state == "failed":
                msg = data.get("errorMsg") or "未知错误"
                raise ExtractionError(f"paddleocr-api: 解析任务失败: {msg}")
            if waited + self._poll_interval_s > self._timeout_s:
                raise ExtractionError(
                    f"paddleocr-api: 轮询超时（>{self._timeout_s:g}s）"
                )
            self._sleep(self._poll_interval_s)
            waited += self._poll_interval_s

    def _download(
        self,
        client: httpx.Client,
        url: str,
        context: str,
    ) -> str:
        """下载结果文本。

        Args:
            client: httpx 客户端。
            url: 结果资源地址。
            context: 错误消息中的资源描述。

        Returns:
            UTF-8 解码后的文本。

        Raises:
            ExtractionError: HTTP 非 2xx 或解码失败。
        """
        response = client.get(url)
        if response.status_code < 200 or response.status_code >= 300:
            raise ExtractionError(
                f"paddleocr-api: 下载{context}失败"
                f"（HTTP {response.status_code}）"
            )
        try:
            return response.content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ExtractionError(
                f"paddleocr-api: {context}不是合法 UTF-8"
            ) from exc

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
        job_id = self._submit_job(client, pdf_path, pdf_bytes)
        result_url = self._wait_for_result_url(client, job_id)
        json_url = result_url.get("jsonUrl")
        markdown_url = result_url.get("markdownUrl")
        warnings: tuple[str, ...] = ()
        markdown: str | None = None
        if isinstance(json_url, str) and json_url:
            jsonl_text = self._download(client, json_url, "JSONL 结果")
            pages = _parse_jsonl_pages(jsonl_text)
            if pages is not None:
                markdown = _build_anchored_markdown(pages)
            else:
                warnings = (_WARN_NO_ANCHORS,)
        else:
            warnings = (_WARN_NO_ANCHORS,)
        if markdown is None:
            if not isinstance(markdown_url, str) or not markdown_url:
                raise ExtractionError(
                    "paddleocr-api: 结果无法解析且缺少 markdownUrl"
                )
            markdown = self._download(client, markdown_url, "Markdown 结果")
            if not markdown.strip():
                raise ExtractionError("paddleocr-api: Markdown 结果为空")
        return ExtractionResult(
            markdown=markdown,
            pages=total_pages,
            backend=self.name,
            backend_version=self.version,
            quality_ok=True,
            warnings=warnings,
        )

    def extract(self, pdf_path: Path) -> ExtractionResult:
        """抽取指定 PDF 的文本。

        Args:
            pdf_path: 待抽取的 PDF 路径。

        Returns:
            带页码锚点或告警的抽取结果，``backend`` 为
            ``"paddleocr-api"``。

        Raises:
            ValueError: api_key 为空（构造时已校验）。
            ExtractionError: 读取、网络、任务失败、超时或解析错误。
        """
        path = Path(pdf_path)
        try:
            pdf_bytes = path.read_bytes()
        except OSError as exc:
            raise ExtractionError(
                f"paddleocr-api: 读取 PDF 失败: {exc}"
            ) from exc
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
            raise ExtractionError(
                f"paddleocr-api: 网络请求失败: {exc}"
            ) from exc
