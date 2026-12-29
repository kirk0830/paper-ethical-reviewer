# docs/guide/ 使用与构建指南

随功能实现逐步补充：

- `usage.md` — CLI 安装、配置、审查流程、事件流说明（CLI 实现后编写）
- `build.md` — PyInstaller onefile 打包与 Tauri 2 NSIS sidecar 构建步骤（已编写，含一键脚本 `scripts/build-desktop.ps1` 与排障）
- `credentials-and-gating.md` — 凭证与门控两层机制：UI 门控（settings.dat）与运行时凭证优先级链（用户输入/证书 > config/凭据管理器 > 服务商环境变量），安装版滞后排查
