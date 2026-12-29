# ADR-0008: 按模型保存思考强度/上下文窗口、单供应商设置页、主页三级联动与底部状态栏

- 状态：Accepted
- 日期：2026-12-29
- 关联：ADR-0006（§5 设置数据结构被本 ADR 取代）、ADR-0007（设置模态与主页布局被本 ADR 扩展）；`docs/design.md` §7、§10；TASK-014、TASK-015
- 用户确认（2026-12-29）：上下文窗口现在接通 CLI；模型表格行支持删除+编辑；红灯判定=Base URL+API Key+至少一个模型；主页三下拉框放左栏新增「模型与参数」卡片。

## 背景

- 现设置把"支持的 reasoning effort"做成全局列表，不符合事实：不同模型支持的思考强度档位与上下文窗口长度各不相同。用户要求把这两项下沉为**每个模型自己的属性**，每个模型单独保存。
- 用户不懂"上下文窗口"术语，要求以 200K/400K/1M 三个友好标签的多选呈现，默认 400K，并折叠进添加模型小页面的「高级选项」。
- 供应商仅支持一个；Base URL 设置后保持显示，API Key 以密码态（圆点/星号）显示，并备注"当前仅支持一个供应商"。
- 模型选择应移到程序主页：三个联动下拉框（模型 → 思考强度 → 上下文窗口），后两者选项来自所选模型的属性。
- 主页右下角需要状态灯+状态文字与开发者署名。

## 决策

### 1. 设置数据模型（取代 ADR-0006 §5 的 models/supported_efforts/selected_effort 结构）

```jsonc
{
  "base_url": "",
  "api_key": "",
  "models": [
    {
      "name": "DeepSeek-V4.1-Flash-1214",
      "efforts": ["low", "medium", "high", "xhigh", "max"],   // 该模型支持的思考强度子集，保序
      "context_windows": ["200K", "400K", "1M"]                // 该模型支持的上下文窗口子集，保序
    }
  ],
  "selected_model": "DeepSeek-V4.1-Flash-1214",
  "selected_effort": "",            // ""=不设置；否则须属于 selected_model.efforts
  "selected_context_window": "400K" // 须属于 selected_model.context_windows
}
```

- `efforts` 合法值仅 `low/medium/high/xhigh/max`，可为空（表示该模型不支持思考强度，主页档位下拉仅"不设置"）。
- `context_windows` 合法值仅 `200K/400K/1M`，每个模型至少一项；添加时默认勾选 `400K`。
- 上下文窗口标签→token 映射固定：`200K=200000`、`400K=400000`、`1M=1000000`。
- 默认设置：单个默认模型 `DeepSeek-V4.1-Flash-1214`，efforts 五档全支持，context_windows 三项全支持，selected_effort=""，selected_context_window="400K"。
- 校验（保存时）：base_url 去空白；models 按 name 去空白去重，name 非空；每个模型 efforts/context_windows 去重保序且仅允许合法值，context_windows 非空；selected_model 须在 models 中（models 非空时）；selected_effort 为空或属于所选模型 efforts；selected_context_window 属于所选模型 context_windows（缺省取 "400K" 若支持否则首项）。
- 加密与存储不变：`%APPDATA%\paper-ethical-reviewer\settings.dat`，DPAPI 当前用户作用域，原子写，api_key 不入日志。
- **迁移**：读取时先按新格式解析；失败则尝试旧格式（`models: string[]` + 全局 `supported_efforts` + `selected_effort`），把每个旧模型名转为 `ModelEntry{name, efforts: 旧 supported_efforts, context_windows: ["200K","400K","1M"]}`，selected_context_window="400K"；两者皆失败才走损坏备份重建（`settings.dat.corrupt-<unix_ms>`）。

### 2. 上下文窗口贯通 CLI（三层）

- **Python CLI**：`env_overrides.py` 新增 `ENV_LLM_CONTEXT_WINDOW = "PAPER_REVIEW_LLM_CONTEXT_WINDOW"`；`apply_env_overrides` 读取该变量，去空白后解析为正整数则覆盖 `cfg.llm.context_window`，空/纯空白/非法整数则保留原值（不报错）。`review` 已调用 apply_env_overrides，自动生效；该值影响 `llm/review.py` 的单次 vs map-reduce 分段判定（`total <= context_window`）。
- **Rust**：`cli.rs` `session_env` 新增常量 `ENV_CONTEXT_WINDOW="PAPER_REVIEW_LLM_CONTEXT_WINDOW"`，当 `settings.selected_context_window` 非空时按映射注入对应 token 数字符串（仅非空注入）。
- **前端**：主页上下文下拉选择即更新 `selected_context_window` 并持久化；Rust 注入使其实际生效。
- 优先级沿用：命令行参数 > `PAPER_REVIEW_LLM_*` 会话环境变量 > config.toml/凭据管理器/服务商环境变量。`docs/guide/usage.md` §2.3 与 `docs/design.md` §7 环境变量表增补该变量。

### 3. 设置页（取代 ADR-0007 设置模态的模型/档位部分）

- **供应商节（单供应商）**：Base URL 输入（设置后保持显示）；API Key 密码态输入 + 眼睛切换；备注文字"当前仅支持一个供应商"。
- **模型节**：标题「已添加」，其右侧（表格右上角）为「添加模型」按钮。下方表格：第 1 列模型名称、第 2 列该模型思考强度胶囊、第 3 列上下文窗口胶囊、第 4 列行内操作（编辑/删除图标按钮，aria-label 含模型名）。空列表显示空态。
- **添加/编辑模型小页面（嵌套模态）**：第 1 行模型代号（model-name）输入；第 2 行思考强度多选（low/medium/high/xhigh/max 芯片，真实 checkbox）；第 3 行折叠于「高级选项」内——上下文窗口多选（200K/400K/1M，默认勾选 400K）。左下角「保存」「清空」按钮：保存→新增/更新表格一行并关闭；清空→重置本小页面表单（不影响表格）。编辑时回填该模型属性。
- 设置模态不再含"当前模型/本次档位"下拉（选择移至主页）；保存仍调用 `save_settings`，成功 toast、错误 role=alert、Esc/遮罩关闭、焦点陷阱与归还保持。

### 4. 主页「模型与参数」卡片与三级联动

- 左栏新增独立卡片「模型与参数」（置于论文输入卡片之上），三个纵向下拉框：
  1. 模型：选项 = 已添加模型 name；
  2. 思考强度：选项 = "不设置" + 所选模型 efforts；
  3. 上下文窗口：选项 = 所选模型 context_windows。
- 联动：切换模型→重填后两个下拉选项，思考强度重置为"不设置"、上下文重置为"400K"（若支持否则首项）；切换档位/上下文→更新选择。任一变更经 `save_settings` 持久化 selected_model/selected_effort/selected_context_window。
- 无模型时三下拉禁用并提示"请先在设置中添加模型"。

### 5. 主页底部状态栏（状态灯 + 署名）

- `#app` 网格行改为 `56px 1fr auto`，底部常驻状态栏（右对齐竖排两行）：
  - 上行：状态灯（圆点）+ 状态文字；
  - 下行：开发者署名 `Developer: kirk0830 <yike.huang@aliyun.com>`，灰色斜体小字。
- 状态灯判定（优先级高→低）：
  1. **红**：供应商未配置（base_url 空 或 api_key 空 或 models 为空）→ 文字提示缺哪项（如"未配置供应商：请填写 Base URL、API Key 并添加模型"）；
  2. **黄**：运行中 → "运行中"；
  3. **红**：上次运行报错 → "运行报错：<error>"；
  4. **黄**：未选择路径 → "待开始，请选择文件/文件夹"；
  5. **绿**：上次运行成功完成 → "已完成"；
  6. **绿**：已选路径且空闲 → "就绪，点击即可开始"。
- 报错状态在开始新运行或更改路径时清除；初始化时读取设置以判定配置态。状态灯颜色均配文字（不单独靠颜色）。运行状态卡片内的徽章/步骤条保留，与底部全局状态灯并存。

## 备选方案

| 方案 | 未采用的原因 |
|---|---|
| 维持全局 supported_efforts | 不同模型能力不同，全局列表错误 |
| 上下文窗口仅存储不接通 CLI | 用户已确认现在接通；否则下拉无实际作用 |
| 上下文窗口用 token 数输入 | 用户不懂术语，200K/400K/1M 友好标签更合适 |
| 多供应商支持 | 用户明确仅支持一个，简化设置与注入 |
| 模型选择留在设置模态 | 用户要求主页可选，运行前就近选择更顺手 |
| 旧 settings.dat 直接丢弃重建 | 迁移保留用户已添加模型，体验更好 |

## 后果

- 三层改动：Python（env_overrides + 测试 + usage.md）、Rust（settings.rs 数据模型/迁移/校验/测试、cli.rs 注入/测试）、前端（types/mock/设置页/主页卡片/底部状态栏）。
- Settings 结构破坏性变更，需旧格式迁移；DPAPI 加密机制不变。
- 切分为 TASK-014（后端：CLI 覆盖 + Rust 数据模型/注入/迁移/测试）与 TASK-015（前端），串行派发。
- 视觉验收沿用 ADR-0007 令牌与 dev 预览桥；底部状态栏与署名纳入验收。
