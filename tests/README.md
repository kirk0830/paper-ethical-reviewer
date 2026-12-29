# tests/ 测试体系

## 框架与布局

- 框架：`pytest`。
- 结构：
  - `unit/` — 纯单元测试（discover 分组、缓存键、质量检测、JSON 解析、报告渲染等），不碰网络与磁盘外路径。
  - `integration/` — 流程级测试（假 LLM / 假 OCR HTTP 服务 + 临时目录，跑通 pipeline）。
  - `fixtures/` — 测试样本与生成脚本（自造 PDF、录制的响应样例）。
- 文件命名：`test_<模块>.py`；pytest 标记 `@pytest.mark.integration` 区分集成测试。

## 规则

- **禁止真实网络请求与付费 API 调用**：HTTP 一律用 `httpx.MockTransport`（或项目统一的假客户端）拦截；不得在测试中读取真实 API key / token。
- **禁止使用真实论文 PDF 作样本**：测试样本用脚本生成的自造 PDF（`fixtures/` 内生成脚本可复现），避免版权与稿件泄露。
- 密钥、凭据管理器访问在测试中必须 stub/mock，不读写真实系统凭据。
- 修 bug 先写复现测试，再修复；新功能与测试同一次提交。
- 测试不得依赖执行顺序；临时文件写入 pytest `tmp_path`，不写仓库目录。
- 不 mock 被测模块自身；只 mock 边界（HTTP、外部可执行文件、系统凭据）。
- 覆盖率目标：核心模块（discover、cache、review 解析、report）逐步达到 80% 以上。

## 常用命令

```bash
pytest -q                      # 全部
pytest tests/unit -q           # 仅单元测试
pytest -m integration -q       # 仅集成测试
```
