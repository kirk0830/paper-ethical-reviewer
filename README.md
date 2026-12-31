# paper-ethical-reviewer

面向课题组的学术论文伦理审查工具：输入已发表论文 PDF（正文 + SI，SI 即支撑信息 Supporting Information），经 PDF 文本化与 LLM（大语言模型）审查，输出结构化审查报告。

- 仓库：<https://github.com/kirk0830/paper-ethical-reviewer>
- 形态：Python CLI（`paper-review`，唯一业务核心）+ Tauri 2 桌面壳（Windows 安装包内附 CLI sidecar）。
- 当前版本：v0.1.3。**主审查流程仅支持 PDF 输入**，其它格式暂不支持。

## 功能特性

- **输入分组（discover）**：对输入路径自动分组，识别每篇论文的正文 PDF 与 SI PDF。
- **分层文本化**：本地 pypdfium2 直接抽取优先；文本质量不达标时走云 OCR（光学字符识别）层，主 MinerU、备 PaddleOCR，按文件 sha256 做幂等缓存。
- **LLM 结构化审查**：对接 OpenAI 兼容接口，输出固定结构的 `report.md` + `report.json`（schema 1.1，`verdict` + `issues`）。
- **可选数值取证（默认关闭）**：seed 重放取证能力默认关闭，需在配置中显式启用（`[forensics] enabled = true`）；涉及沙箱重放与外部数据获取，未启用时不影响主审查流程。
- **凭据安全**：API Key / token 仅存于 Windows 凭据管理器或环境变量，不写入配置文件、报告或日志。

## 快速开始

环境由 [pixi](https://pixi.sh) 管理（Python 3.12），在仓库根目录执行：

```bash
pixi install
pixi run paper-review --help
pixi run paper-review config show
```

配置 LLM 接口与密钥（密钥走凭据管理器，命令会隐藏输入；不要把真实密钥写入文件或命令历史）：

```bash
pixi run paper-review config set llm.base_url https://api.example.com/v1
pixi run paper-review config set llm.model your-model
pixi run paper-review config set-key llm.api_key
pixi run paper-review config test
```

开始审查（输入可为单个 PDF 或包含论文 PDF 的目录）：

```bash
pixi run paper-review review path/to/paper.pdf
```

报告默认输出到 `reports/<paper-id>/`。

如已拿到分发的便携证书 `.cert`，可直接通过 `--cert` 注入 LLM/OCR 配置（无需写环境变量或凭据管理器），并用 `--cache-dir` 指定非 C 盘缓存目录（存放 OCR 文本、页面渲染图像与长论文分批断点检查点，支持失败后重跑复用已完成批次）：

```bash
pixi run paper-review review path/to/paper.pdf \
    --cert my-config.cert --cache-dir E:/paper-review-cache
```

桌面端首次启动会弹出中文「选择缓存目录」窗口，并可在设置页「导入证书」。

桌面壳开发运行（需先按构建指南配好 Node/Rust 工具链）：

```bash
cd desktop
npm install
npm run tauri dev
```

## 构建与分发

从源码构建 CLI 单文件 exe 与桌面安装包（Tauri NSIS，含 CLI sidecar）的完整步骤见
[docs/guide/build.md](docs/guide/build.md)，一键脚本为 `scripts/build-desktop.ps1`。
使用与配置细节见 [docs/guide/usage.md](docs/guide/usage.md)。

## 许可证

本项目采用 **PolyForm Noncommercial License 1.0.0**，**禁止任何商业使用**；允许个人、科研、教学与非营利机构在许可条款下使用、修改与分发，须保留许可证与版权声明。全文见 [LICENSE](LICENSE)。

© 2026 kirk0830

## 问题反馈

发现 bug 或有功能建议，请到仓库 Issues 提交：<https://github.com/kirk0830/paper-ethical-reviewer/issues>。

## 文档

- [docs/guide/usage.md](docs/guide/usage.md)：CLI 安装、配置、审查流程与事件流说明
- [docs/guide/build.md](docs/guide/build.md)：CLI 打包与桌面安装包构建指南
- [docs/design.md](docs/design.md)：设计定稿
- [docs/adr/](docs/adr/README.md)：架构决策记录
- [RULES.md](RULES.md)：项目工作规则
