# TASK-005: 云端 OCR 适配器（MinerU 主 / PaddleOCR 备）与抽取编排

- 状态：Accepted
- 依赖：TASK-001（骨架）、TASK-003（`extract/base.py`、`extract/cache.py`）
- 设计依据：`docs/design.md` §4.2、§4.3、§4.4；ADR-0002；`docs/research/ocr-options.md`；`RULES.md` §5、§7
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

实现 `extract/mineru_api.py`、`extract/paddleocr_api.py`、`extract/service.py`，提供按 `auto / always / local` 模式与主备降级链进行文本化并吞入缓存的统一入口，全部以 `httpx.MockTransport` 离线测试。

## 背景与可用资料

- MinerU.net 精准解析 API 文档：https://mineru.net/apiManage/docs （v4：提交任务/上传→轮询→下载 zip；`full.md`、`content_list.json`；Bearer token；单文件 ≤200 页 / 200MB；`is_ocr=true`）。
- PaddleOCR 官方云 API：从 https://www.paddleocr.ai/ 官方文档核实；每日免费额度约 20000 页。若官方文档无法访问或接口细节不完整：按可得文档实现，把不确定的端点/字段提取为模块常量，并在交付报告"假设与待决"中明确列出（标"不确定"）。
- 实现前可用 WebSearch / WebFetch 核实接口细节；**不得**在测试或实现中真实调用付费/云服务。

## 接口契约

### `extract/service.py`

```python
@dataclass(frozen=True)
class ExtractOutcome:
    result: ExtractionResult
    cache_hit: bool
    backend: str               # == result.backend

def extract_pdf(
    pdf_path: Path,
    sha256: str,
    *,
    mode: str,                                          # "auto" | "always" | "local"
    cache: ExtractCache,
    local: Extractor | None = None,
    cloud_extractors: Mapping[str, Extractor] | None = None,
    cloud_order: Sequence[str] = (),                    # 如 ("mineru", "paddleocr")
    no_cache: bool = False,
) -> ExtractOutcome
```

行为：

- `local` 模式：必须提供 `local`，否则 `ExtractionError`；查缓存（`no_cache=True` 时跳过）→ `local.extract` → 写缓存 → 返回。
- `always` 模式：按 `cloud_order` 依次取 `cloud_extractors` 中存在的后端：先查该后端缓存，命中即返回；未命中执行 `extract` 并写缓存；某后端抛任何异常则记录并尝试下一个；链为空或全部失败 → `ExtractionError`（汇总各后端失败原因）。
- `auto` 模式：必须提供 `local`；先跑本地（含缓存）：若 `quality_ok` 返回；若 `quality_ok=False` 或抛 `ExtractionError` → 走 `always` 的云端链；云端链为空或全失败 → `ExtractionError`（说明"本地文本层不合格且无可用云端 OCR 结果/凭据"及原因）。本地不合格结果仍写入本地缓存（缓存键按后端隔离，下次可跳过重复抽取）。
- 缓存键：`cache.get(pdf_sha256, extractor.name, extractor.version)` / `put(...)`。
- `ExtractionResult.backend` 由各 extractor 自己填写。

### `extract/mineru_api.py`

```python
MINERU_API_BASE = "https://mineru.net/api/v4"

class MinerUApiExtractor:
    name = "mineru-api"
    version = "1"
    def __init__(self, token: str, *, base_url: str = MINERU_API_BASE,
                 transport: httpx.BaseTransport | None = None,
                 poll_interval_s: float = 3.0, timeout_s: float = 600.0,
                 sleep: Callable[[float], None] = time.sleep,
                 http_timeout_s: float = 60.0,
                 max_pages_per_request: int = 200) -> None
    def extract(self, pdf_path: Path) -> ExtractionResult
```

- 流程（按官方 v4 文档实现，字段名以文档为准）：申请上传链接（`POST /file-urls/batch`，Bearer 鉴权，body 含 `files: [{"name": ..., "is_ocr": true, "data_id": ...}]` 及解析选项）→ 向返回的预签名 URL `PUT` 文件字节 → 轮询 `GET /extract-results/batch/{batch_id}` 直到 `done` → 下载 `full_zip_url` → 解析 zip。
- zip 解析：读取 `full.md`（UTF-8；zip 内可能带子目录，按文件名定位）；若 zip 含 `content_list.json`（列表，元素含 `page_idx` 等字段），据此重建带 `<!-- page: N -->` 锚点（1 起）的 Markdown；重建过程中遇到无法识别的结构或缺失 `page_idx` → 退回 `full.md` 并在 `warnings` 追加 `"page anchors unavailable"`。至少保证：返回的 `markdown` 非空，`pages` 为 PDF 总页数，`backend="mineru-api"`、`backend_version=self.version`、`quality_ok=True`。
- 轮询：每 `poll_interval_s` 用注入的 `sleep` 等待；超过 `timeout_s` 抛 `ExtractionError`；任务状态失败（如 `failed`）立即抛 `ExtractionError`（含 `err_msg` 若存在）；HTTP 非 2xx 或业务码非 0 抛 `ExtractionError`（含简短消息）。
- 超限拆分：用 pypdfium2 读取页数；页数 > `max_pages_per_request` 或文件 > 200MB 时，用 `tempfile.TemporaryDirectory` 按页拆成 ≤`max_pages_per_request` 页的子 PDF（`PdfDocument.new()` + `import_pages` + `save`），逐份提交并把各自 markdown 的页码锚点按起始页偏移重编号后拼接；`warnings` 记录拆分信息。
- token 为空 → 构造或调用时 `ValueError`。

### `extract/paddleocr_api.py`

```python
PADDLEOCR_API_BASE = ...   # 以官方文档为准

class PaddleOcrApiExtractor:
    name = "paddleocr-api"
    version = "1"
    def __init__(self, api_key: str, *, base_url: str = PADDLEOCR_API_BASE,
                 transport: httpx.BaseTransport | None = None,
                 poll_interval_s: float = 3.0, timeout_s: float = 600.0,
                 sleep: Callable[[float], None] = time.sleep,
                 http_timeout_s: float = 60.0) -> None
    def extract(self, pdf_path: Path) -> ExtractionResult
```

- 按官方文档实现与 MinerU 同等的契约：返回 `ExtractionResult`（`backend="paddleocr-api"`、`quality_ok=True`、含 `<!-- page: N -->` 锚点或 warnings 说明），失败抛 `ExtractionError`，支持 `MockTransport` 离线测试与注入 `sleep`。
- 接口尚不确定的部分集中在模块常量与解析函数中，便于日后修正。

## 测试（`tests/unit/`）

- `test_mineru_api.py`（`httpx.MockTransport` 模拟上传/轮询/下载；zip 用内存构造）：完整成功流程（上传→轮询 running→done→下载→`full.md`）；带 `content_list.json` 时重建页码锚点；缺失/异常 content_list 时回退 `full.md` + warning；任务失败状态抛 `ExtractionError`；轮询超时抛错（注入 `sleep` 不真实等待）；HTTP 错误码/业务码非 0 抛错；token 为空报错；`max_pages_per_request=2` 时 5 页自造 PDF（`tests/fixtures/pdf_factory.py`）被拆成 3 次提交且合并后页锚点连续正确。
- `test_paddleocr_api.py`：按实际实现的接口用 `MockTransport` 覆盖成功、失败、超时、空 key 报错。
- `test_extract_service.py`（假 extractor 类 + `ExtractCache(tmp_path)` + 自造 PDF 字节）：`local` 模式 ok 与本地失败；`auto` 模式本地合格不触云；`auto` 本地 `quality_ok=False`→走主云；主云失败→降级备用云；主云缓存命中不再调用；`always` 模式；云端链为空/全失败报错；`no_cache=True` 强制重抽；返回 `cache_hit` 与 `backend` 正确。

## 验收标准

1. `pixi run ruff check .` 与 `pixi run ruff format --check .` 退出码 0。
2. `pixi run pytest -q` 全部通过；无真实网络调用。
3. `git status --short` 仅含本卡文件（`extract/mineru_api.py`、`extract/paddleocr_api.py`、`extract/service.py`、对应测试及必要的 `extract/__init__.py` 导出）。
4. 交付报告中明确说明 PaddleOCR 接口哪些字段已核实、哪些为"不确定"假设。

## 禁区

- 不改 `extract/local.py`、`extract/cache.py`、`extract/base.py`（除发现契约缺陷需在报告中说明的最小修正）、`cli.py`、`pipeline.py` 等；不改文档；不新增第三方依赖。
- 不把任何 token 写入代码、日志或测试。
- 不 `git commit` / `git push`；不向任何人提问（**子代理禁止提问**），歧义按本卡默认执行并写入报告；临时文件只放 `scratch/`。

## 交付报告格式（≤ 350 字）

完成事项、新增/修改文件、命令结果摘要（ruff / pytest 数量）、假设与待决（含接口核实情况）、未完成项。

## 验收记录

- [2026-12-29] 验收：通过。`ruff check` ✓、`ruff format --check` ✓（38 files）、`pytest -q` 292 passed；审阅 `service.py` 编排与 `mineru_api.py` / `paddleocr_api.py` 接口实现，符合契约与设计。接口核实：MinerU v4（file-urls/batch、extract-results/batch、full.md、content_list.json）与 PaddleOCR 异步 API（`https://paddleocr.aistudio-app.com/api/v2/ocr/jobs`，20000 页/日）均据官方文档。接受的待决：PaddleOCR 默认模型为 `PaddleOCR-VL-1.6`（常量可改）；PaddleOCR 未做页数拆分；`no_cache` 重抽后仍写缓存。
