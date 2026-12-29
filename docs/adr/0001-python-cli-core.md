# ADR-0001: 以 Python CLI 作为唯一业务核心与整体技术栈

- 状态：Accepted
- 日期：2026-12-29
- 关联：`docs/design.md` §1、§9、§10

## 背景

- 目标用户为 Windows 10/11 科研人员，需要先跑通命令行，再提供桌面前端。
- 用户明确要求：前端只做设置、拉起 CLI、展示进度与报告，业务逻辑以 CLI 为中心。
- PDF 解析与 OCR 生态（pypdfium2、MinerU、PaddleOCR）均以 Python 为先。
- 分发需要轻量、安装简单。

## 决策

- 采用 Python 3.12+ 单包，入口命令 `paper-review`，业务逻辑全部在 CLI 内实现。
- 基础依赖：`typer`（CLI）、`httpx`（HTTP）、`pydantic`（数据模型/校验）、`pypdfium2`（本地 PDF）、`platformdirs`（路径）、`keyring`（Windows 凭据管理器）。
- CLI 为桌面前端提供 `--events -` 的 NDJSON（每行一个 JSON）事件流协议；GUI 不复制任何业务逻辑。
- 后期桌面壳（ADR-0004）通过子进程方式调用 CLI。

## 备选方案

| 方案 | 未采用的原因 |
|---|---|
| 核心库 + 多前端各自集成 | GUI 需重复实现编排逻辑，两套行为易漂移 |
| Node/Electron 全栈实现 | PDF/OCR 生态弱，安装包重，与已选的 Tauri 壳不匹配 |
| Rust 实现核心 | 开发成本高，OCR 生态接入困难 |

## 后果

- CLI 的参数、事件流、退出码成为稳定契约，需要文档与测试保障兼容。
- 界面变化不影响业务实现；换壳只需遵循同一协议。
