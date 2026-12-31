import './style.css';
import guideBatchFolderLog from './assets/guide/12-batch-open-folder-log.png';
import guideBatchFinal from './assets/guide/09-batch-final-table.png';
import guideBatchReportP1 from './assets/guide/10-batch-report-paper1.png';
import guideBatchReportP3 from './assets/guide/11-batch-report-paper3.png';
import guideBatchRunning from './assets/guide/08-batch-running-table.png';
import guideClassicExportLog from './assets/guide/07-classic-export-log.png';
import guideClassicLocked from './assets/guide/05-classic-locked-export.png';
import guideClassicReport from './assets/guide/06-classic-report.png';
import guideSimpleExportLog from './assets/guide/04-simple-export-log.png';
import guideSimpleInput from './assets/guide/01-simple-input-export.png';
import guideSimpleReport from './assets/guide/03-simple-report.png';
import guideSimpleRunning from './assets/guide/02-simple-running.png';
import { invoke, listen, openDialog } from './bridge';
import { icon, type IconName } from './icons';
import { decorateReport, extractRisk, renderReport } from './markdown';
import {
  ALL_EFFORTS,
  CONTEXT_WINDOWS,
  DEFAULT_CONTEXT_WINDOW,
  DEFAULT_VISION_DPI,
  VISION_DPIS,
  type ModelEntry,
  type OcrConfig,
  type RunEventPayload,
  type RunExitPayload,
  type Settings,
} from './types';
import { showToast, trapFocus } from './ui';
import {
  checkForUpdate,
  getLocalVersion,
  getUpdateState,
  type UpdateResult,
} from './update';

function byId<T extends HTMLElement>(id: string): T {
  const element = document.getElementById(id);
  if (element === null) {
    throw new Error(`缺少界面元素: ${id}`);
  }
  return element as T;
}

const THEME_KEY = 'per-theme';
const MAX_LOG_LINES = 5000;
const STICK_THRESHOLD = 40;

type Theme = 'light' | 'dark';
type StepKey = string;
type StepState = 'pending' | 'active' | 'done' | 'error' | 'skip';
type RunKind = 'review' | 'extract';

const BASE_STEPS: ReadonlyArray<{ key: StepKey; label: string }> = [
  { key: 'extract', label: '文本抽取' },
  { key: 'llm', label: '模型审查' },
  { key: 'report', label: '报告生成' },
];

// ---------- DOM references ----------

const homeModelSelect = byId<HTMLSelectElement>('home-model-select');
const homeEffortSelect = byId<HTMLSelectElement>('home-effort-select');
const homeContextSelect = byId<HTMLSelectElement>('home-context-select');
const homeModelHint = byId<HTMLParagraphElement>('home-model-hint');

const globalStatusDot = byId<HTMLSpanElement>('global-status-dot');
const globalStatusText = byId<HTMLSpanElement>('global-status-text');

const updateLink = byId<HTMLAnchorElement>('update-link');
const themeToggle = byId<HTMLButtonElement>('theme-toggle');
const guideBtn = byId<HTMLButtonElement>('guide-btn');
const settingsBtn = byId<HTMLButtonElement>('settings-btn');

const pathInput = byId<HTMLInputElement>('path-input');
const pathError = byId<HTMLParagraphElement>('path-error');
const browseFileBtn = byId<HTMLButtonElement>('browse-file-btn');
const browseFolderBtn = byId<HTMLButtonElement>('browse-folder-btn');
const exportEnabledInput = byId<HTMLInputElement>('export-enabled-input');
const exportControls = byId<HTMLDivElement>('export-controls');
const exportDirInput = byId<HTMLInputElement>('export-dir-input');
const exportDirBrowseBtn = byId<HTMLButtonElement>('export-dir-browse-btn');
const exportHint = byId<HTMLParagraphElement>('export-hint');
const reviewBtn = byId<HTMLButtonElement>('review-btn');
const extractBtn = byId<HTMLButtonElement>('extract-btn');
const cancelBtn = byId<HTMLButtonElement>('cancel-btn');

const stepsEl = byId<HTMLOListElement>('steps');
const detailsEl = byId<HTMLDListElement>('details');
const statusLine = byId<HTMLParagraphElement>('status-line');
const tipsPlaceholder = byId<HTMLParagraphElement>('tips-placeholder');

const tabReport = byId<HTMLButtonElement>('tab-report');
const tabLog = byId<HTMLButtonElement>('tab-log');
const copyReportBtn = byId<HTMLButtonElement>('copy-report-btn');
const panelReport = byId<HTMLDivElement>('panel-report');
const panelLog = byId<HTMLDivElement>('panel-log');
const batchTableWrap = byId<HTMLDivElement>('batch-table-wrap');
const batchTbody = byId<HTMLTableSectionElement>('batch-tbody');
const reportScroll = byId<HTMLDivElement>('report-scroll');
const reportEmpty = byId<HTMLDivElement>('report-empty');
const reportBatchEmpty = byId<HTMLDivElement>('report-batch-empty');
const reportView = byId<HTMLDivElement>('report-view');
const progressPaperNameEl = byId<HTMLSpanElement>('progress-paper-name');
const reportIdEl = byId<HTMLSpanElement>('report-id');
const reportDirEl = byId<HTMLSpanElement>('report-dir');
const reportRiskEl = byId<HTMLSpanElement>('report-risk');
const reportContentEl = byId<HTMLElement>('report-content');
const logPanel = byId<HTMLDivElement>('log-panel');
const logEmpty = byId<HTMLDivElement>('log-empty');
const scrollBottomBtn = byId<HTMLButtonElement>('scroll-bottom-btn');

const settingsModal = byId<HTMLDivElement>('settings-modal');
const modalCard = settingsModal.querySelector<HTMLDivElement>('.modal-card');
const settingsCloseBtn = byId<HTMLButtonElement>('settings-close-btn');
const baseUrlInput = byId<HTMLInputElement>('base-url-input');
const apiKeyInput = byId<HTMLInputElement>('api-key-input');
const apiKeyToggle = byId<HTMLButtonElement>('api-key-toggle');
const certBadge = byId<HTMLSpanElement>('cert-badge');
const certHint = byId<HTMLSpanElement>('cert-hint');
const certImportBtn = byId<HTMLButtonElement>('cert-import-btn');
const certUninstallBtn = byId<HTMLButtonElement>('cert-uninstall-btn');
const settingsTutorialLink = byId<HTMLButtonElement>(
  'settings-tutorial-link',
);
const settingsTablist = settingsModal.querySelector<HTMLElement>(
  '.settings-nav',
);
const settingsPanelsEl = settingsModal.querySelector<HTMLDivElement>(
  '.settings-panels',
);
const settingsTabs: HTMLButtonElement[] = [
  byId<HTMLButtonElement>('settings-tab-general'),
  byId<HTMLButtonElement>('settings-tab-model'),
  byId<HTMLButtonElement>('settings-tab-ocr'),
  byId<HTMLButtonElement>('settings-tab-advanced'),
  byId<HTMLButtonElement>('settings-tab-about'),
];
const ABOUT_TAB_INDEX = settingsTabs.length - 1;
const settingsPanels: HTMLDivElement[] = [
  byId<HTMLDivElement>('settings-panel-general'),
  byId<HTMLDivElement>('settings-panel-model'),
  byId<HTMLDivElement>('settings-panel-ocr'),
  byId<HTMLDivElement>('settings-panel-advanced'),
  byId<HTMLDivElement>('settings-panel-about'),
];
const aboutVersionEl = byId<HTMLSpanElement>('about-version');
const latestVersionLine = byId<HTMLParagraphElement>('latest-version-line');
const checkUpdateBtn = byId<HTMLButtonElement>('check-update-btn');
const releaseNotesEl = byId<HTMLDivElement>('release-notes');
const downloadReleaseLink = byId<HTMLAnchorElement>('download-release-link');
const ocrModeSelect = byId<HTMLSelectElement>('ocr-mode-select');
const ocrProviderSelect = byId<HTMLSelectElement>('ocr-provider-select');
const ocrFallbackSelect = byId<HTMLSelectElement>('ocr-fallback-select');
const mineruTokenInput = byId<HTMLInputElement>('mineru-token-input');
const mineruTokenToggle = byId<HTMLButtonElement>('mineru-token-toggle');
const paddleKeyInput = byId<HTMLInputElement>('paddle-key-input');
const paddleKeyToggle = byId<HTMLButtonElement>('paddle-key-toggle');
const paddleUrlInput = byId<HTMLInputElement>('paddle-url-input');
const paddleModelInput = byId<HTMLInputElement>('paddle-model-input');
const ocrAdvancedToggle = byId<HTMLButtonElement>('ocr-advanced-toggle');
const ocrAdvancedPanel = byId<HTMLDivElement>('ocr-advanced-panel');
const visionEnabledInput = byId<HTMLInputElement>('vision-enabled-input');
const visionDpiSelect = byId<HTMLSelectElement>('vision-dpi-select');
const forensicsEnabledInput = byId<HTMLInputElement>('forensics-enabled-input');
const forensicsVisionBaseUrlInput = byId<HTMLInputElement>(
  'forensics-vision-base-url-input',
);
const forensicsVisionModelInput = byId<HTMLInputElement>(
  'forensics-vision-model-input',
);
const maxTokensInput = byId<HTMLInputElement>('max-tokens-input');
const maxTokensError = byId<HTMLParagraphElement>('max-tokens-error');
const cacheDirInput = byId<HTMLInputElement>('cache-dir-input');
const cacheDirBrowseBtn = byId<HTMLButtonElement>('cache-dir-browse-btn');
const retentionDirInput = byId<HTMLInputElement>('retention-dir-input');
const retentionOpenBtn = byId<HTMLButtonElement>('retention-open-btn');
const modelsTbody = byId<HTMLTableSectionElement>('models-tbody');
const addModelBtn = byId<HTMLButtonElement>('add-model-btn');
const settingsError = byId<HTMLDivElement>('settings-error');
const settingsCancelBtn = byId<HTMLButtonElement>('settings-cancel-btn');
const settingsSaveBtn = byId<HTMLButtonElement>('settings-save-btn');
const saveSpinner = settingsSaveBtn.querySelector<HTMLSpanElement>('[data-spinner]');

const cacheDirModal = byId<HTMLDivElement>('cache-dir-modal');
const cacheDirModalCard = cacheDirModal.querySelector<HTMLDivElement>(
  '.modal-card',
);
const cacheDirModalError = byId<HTMLDivElement>('cache-dir-modal-error');
const firstCacheDirInput = byId<HTMLInputElement>('first-cache-dir-input');
const firstCacheDirBrowseBtn = byId<HTMLButtonElement>(
  'first-cache-dir-browse-btn',
);
const firstCacheDirConfirmBtn = byId<HTMLButtonElement>(
  'first-cache-dir-confirm-btn',
);
const firstCacheDirDefaultBtn = byId<HTMLButtonElement>(
  'first-cache-dir-default-btn',
);

const modelModal = byId<HTMLDivElement>('model-modal');
const modelModalCard = modelModal.querySelector<HTMLDivElement>('.modal-card');
const modelModalTitle = byId<HTMLHeadingElement>('model-modal-title');
const modelModalCloseBtn = byId<HTMLButtonElement>('model-modal-close-btn');
const modelNameInput = byId<HTMLInputElement>('model-name-input');
const modelEffortsGroup = byId<HTMLDivElement>('model-efforts-group');
const modelContextGroup = byId<HTMLDivElement>('model-context-group');
const advancedToggle = byId<HTMLButtonElement>('advanced-toggle');
const advancedPanel = byId<HTMLFieldSetElement>('advanced-panel');
const modelFormError = byId<HTMLDivElement>('model-form-error');
const modelSaveBtn = byId<HTMLButtonElement>('model-save-btn');
const modelClearBtn = byId<HTMLButtonElement>('model-clear-btn');

const tutorialModal = byId<HTMLDivElement>('tutorial-modal');
const tutorialCard = tutorialModal.querySelector<HTMLDivElement>('.modal-card');
const tutorialCloseBtn = byId<HTMLButtonElement>('tutorial-close-btn');
const tutorialCloseFooterBtn = byId<HTMLButtonElement>(
  'tutorial-close-footer-btn',
);
const tutorialTablist = tutorialModal.querySelector<HTMLDivElement>(
  '.tutorial-tabs',
);
const tutorialTabs: HTMLButtonElement[] = [
  byId<HTMLButtonElement>('tutorial-tab-llm'),
  byId<HTMLButtonElement>('tutorial-tab-paddle'),
  byId<HTMLButtonElement>('tutorial-tab-mineru'),
  byId<HTMLButtonElement>('tutorial-tab-forensics'),
];
const tutorialPanels: HTMLDivElement[] = [
  byId<HTMLDivElement>('tutorial-panel-llm'),
  byId<HTMLDivElement>('tutorial-panel-paddle'),
  byId<HTMLDivElement>('tutorial-panel-mineru'),
  byId<HTMLDivElement>('tutorial-panel-forensics'),
];

const guideModal = byId<HTMLDivElement>('guide-modal');
const guideCard = guideModal.querySelector<HTMLDivElement>('.modal-card');
const guideCloseBtn = byId<HTMLButtonElement>('guide-close-btn');
const guideCloseFooterBtn = byId<HTMLButtonElement>('guide-close-footer-btn');
const guideTablist = guideModal.querySelector<HTMLDivElement>('.guide-tabs');
const guidePanelsEl = byId<HTMLDivElement>('guide-panels');
const guideTabs: HTMLButtonElement[] = [
  byId<HTMLButtonElement>('guide-tab-simple'),
  byId<HTMLButtonElement>('guide-tab-classic'),
  byId<HTMLButtonElement>('guide-tab-advanced'),
];
const guidePanels: HTMLDivElement[] = [
  byId<HTMLDivElement>('guide-panel-simple'),
  byId<HTMLDivElement>('guide-panel-classic'),
  byId<HTMLDivElement>('guide-panel-advanced'),
];

// ---------- State ----------

let running = false;
let runKind: RunKind = 'review';
let runFinishedSeen = false;
let currentReportDir = '';

type BatchRowState = 'pending' | 'active' | 'done' | 'error' | 'partial';

interface BatchRow {
  paperId: string;
  name: string;
  sourceDir: string;
  status: string;
  state: BatchRowState;
  reportDir: string;
  reportReady: boolean;
  rowEl: HTMLTableRowElement;
  nameCell: HTMLTableCellElement;
  statusText: HTMLDivElement;
  reportBtn: HTMLButtonElement;
  folderBtn: HTMLButtonElement;
}

let batchMode = false;
let batchRows: BatchRow[] = [];
let batchCurrentPaperId = '';

let currentSettings: Settings | null = null;
let settingsOpener: HTMLElement | null = null;
let certLocked = false;
let activeSettingsTab = 0;

let tutorialOpener: HTMLElement | null = null;
let activeTutorialTab = 0;

let guideOpener: HTMLElement | null = null;
let activeGuideTab = 0;

let modalModels: ModelEntry[] = [];
let modalSelectedModel = '';
let modalSelectedEffort = '';
let modalSelectedContext = '';

let editingModelName: string | null = null;
let modelFormEfforts = new Set<string>();
let modelFormContexts = new Set<string>();
let modelModalOpener: HTMLElement | null = null;

let lastRunError = '';
let lastRunSucceeded = false;
let saveQueue: Promise<void> = Promise.resolve();
let mergeStarted = false;
let cacheDirPromptSaving = false;

type PathKind = 'file' | 'dir' | 'missing';
let inputPathKind: PathKind = 'missing';
let pathKindTimer: number | null = null;
let pathKindRequestId = 0;
let retentionDir = '';

let logStick = true;

interface RunDetails {
  paper?: string;
  file?: string;
  backend?: string;
  cache?: string;
  pages?: number;
  model?: string;
  mode?: string;
  batch?: string;
  calls?: number;
  tokens?: string;
  elapsed?: string;
}

let runDetails: RunDetails = {};
let runStartTime = 0;
let elapsedTimer: number | null = null;

// ---------- Icons & theme ----------

function mountIcons(): void {
  const nodes = document.querySelectorAll<HTMLElement>('[data-icon]');
  for (const node of nodes) {
    const name = node.dataset.icon as IconName;
    const size = Number(node.dataset.iconSize ?? '16');
    node.innerHTML = icon(name, size);
  }
}

function readStoredTheme(): Theme | null {
  try {
    const value = window.localStorage.getItem(THEME_KEY);
    return value === 'light' || value === 'dark' ? value : null;
  } catch {
    return null;
  }
}

function storeTheme(theme: Theme): void {
  try {
    window.localStorage.setItem(THEME_KEY, theme);
  } catch {
    // Storage may be unavailable; theme still applies for this session.
  }
}

function applyTheme(theme: Theme): void {
  const root = document.documentElement;
  root.classList.add('theme-switching');
  root.dataset.theme = theme;
  void root.offsetWidth;
  root.classList.remove('theme-switching');
  const isDark = theme === 'dark';
  const label = isDark ? '日光模式' : '夜晚模式';
  themeToggle.innerHTML =
    icon(isDark ? 'sun' : 'moon', 16) + `<span>${label}</span>`;
  themeToggle.setAttribute('aria-label', label);
  themeToggle.title = label;
}

function initTheme(): void {
  const media = window.matchMedia('(prefers-color-scheme: dark)');
  const stored = readStoredTheme();
  const initial: Theme = stored ?? (media.matches ? 'dark' : 'light');
  applyTheme(initial);
  themeToggle.addEventListener('click', () => {
    const current =
      document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
    const next: Theme = current === 'dark' ? 'light' : 'dark';
    storeTheme(next);
    applyTheme(next);
  });
  media.addEventListener('change', (event) => {
    if (readStoredTheme() === null) {
      applyTheme(event.matches ? 'dark' : 'light');
    }
  });
}

// ---------- Helpers ----------

function errorMessage(error: unknown): string {
  if (error instanceof Error) {
    return error.message;
  }
  return String(error);
}

function updateTipsPlaceholder(): void {
  tipsPlaceholder.hidden = !statusLine.hidden || !detailsEl.hidden;
}

function setStatusLine(text: string): void {
  statusLine.textContent = text;
  statusLine.hidden = text.length === 0;
  updateTipsPlaceholder();
}

function formatEventDetail(payload: RunEventPayload): string {
  const rest: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(payload)) {
    if (key !== 'event') {
      rest[key] = value;
    }
  }
  return Object.keys(rest).length > 0 ? JSON.stringify(rest) : '';
}

// ---------- Global status bar ----------

type GlobalTone = 'red' | 'yellow' | 'green';

interface GlobalStatus {
  tone: GlobalTone;
  text: string;
}

interface GlobalStatusState {
  baseUrl: string;
  apiKey: string;
  modelCount: number;
  running: boolean;
  lastRunError: string;
  path: string;
  lastRunSucceeded: boolean;
}

function deriveStatus(state: GlobalStatusState): GlobalStatus {
  const missingUrl = state.baseUrl.trim().length === 0;
  const missingKey = state.apiKey.length === 0;
  const missingModels = state.modelCount === 0;
  if (missingModels) {
    const fill: string[] = [];
    if (missingUrl) {
      fill.push('Base URL');
    }
    if (missingKey) {
      fill.push('API Key');
    }
    const suffix = fill.length > 0 ? `（并填写 ${fill.join('、')}）` : '';
    return { tone: 'red', text: `未配置供应商：请添加模型${suffix}` };
  }
  if (state.running) {
    return { tone: 'yellow', text: '运行中' };
  }
  if (state.lastRunError.length > 0) {
    return { tone: 'red', text: `运行报错：${state.lastRunError}` };
  }
  if (state.path.trim().length === 0) {
    return { tone: 'yellow', text: '待开始，请选择文件/文件夹' };
  }
  if (state.lastRunSucceeded) {
    return { tone: 'green', text: '已完成' };
  }
  if (missingUrl || missingKey) {
    const missing: string[] = [];
    if (missingUrl) {
      missing.push('Base URL');
    }
    if (missingKey) {
      missing.push('API Key');
    }
    return {
      tone: 'yellow',
      text: `${missing.join('/')} 未填：将回退系统凭据/环境变量`,
    };
  }
  return { tone: 'green', text: '就绪，点击即可开始' };
}

function updateGlobalStatus(): void {
  const settings = currentSettings;
  const status = deriveStatus({
    baseUrl: settings?.base_url ?? '',
    apiKey: settings?.api_key ?? '',
    modelCount: settings?.models.length ?? 0,
    running,
    lastRunError,
    path: pathInput.value,
    lastRunSucceeded,
  });
  globalStatusDot.className = `statusbar__dot statusbar__dot--${status.tone}`;
  globalStatusText.textContent = status.text;
  globalStatusText.title = status.text;
}

function clearRunOutcome(): void {
  lastRunError = '';
  lastRunSucceeded = false;
  updateGlobalStatus();
}

// ---------- Home model controls ----------

function cloneModelEntry(entry: ModelEntry): ModelEntry {
  return {
    name: entry.name,
    efforts: [...entry.efforts],
    context_windows: [...entry.context_windows],
  };
}

function cloneSettings(value: Settings): Settings {
  return {
    base_url: value.base_url,
    api_key: value.api_key,
    models: value.models.map(cloneModelEntry),
    selected_model: value.selected_model,
    selected_effort: value.selected_effort,
    selected_context_window: value.selected_context_window,
    max_tokens: value.max_tokens,
    ocr: {
      mode: value.ocr.mode,
      cloud_provider: value.ocr.cloud_provider,
      fallback_provider: value.ocr.fallback_provider,
      mineru: { token: value.ocr.mineru.token },
      paddleocr: {
        api_key: value.ocr.paddleocr.api_key,
        url: value.ocr.paddleocr.url,
        model: value.ocr.paddleocr.model,
      },
    },
    vision_enabled: value.vision_enabled,
    vision_dpi: value.vision_dpi,
    forensics_enabled: value.forensics_enabled,
    forensics_vision_base_url: value.forensics_vision_base_url,
    forensics_vision_model: value.forensics_vision_model,
    cert_installed: value.cert_installed,
    cache_dir: value.cache_dir,
    cache_dir_prompted: value.cache_dir_prompted,
    export_enabled: value.export_enabled,
    export_dir: value.export_dir,
  };
}

function defaultContextFor(entry: ModelEntry): string {
  if (entry.context_windows.includes(DEFAULT_CONTEXT_WINDOW)) {
    return DEFAULT_CONTEXT_WINDOW;
  }
  return entry.context_windows[0] ?? '';
}

function appendOption(
  select: HTMLSelectElement,
  value: string,
  label: string,
): void {
  const option = document.createElement('option');
  option.value = value;
  option.textContent = label;
  select.appendChild(option);
}

function renderHomeControls(): void {
  const settings = currentSettings;
  const models = settings?.models ?? [];
  const hasModels = models.length > 0;
  homeModelSelect.disabled = !hasModels;
  homeEffortSelect.disabled = !hasModels;
  homeContextSelect.disabled = !hasModels;
  homeModelHint.hidden = hasModels;
  homeModelSelect.replaceChildren();
  homeEffortSelect.replaceChildren();
  homeContextSelect.replaceChildren();
  if (!hasModels || settings === null) {
    appendOption(homeModelSelect, '', '—');
    appendOption(homeEffortSelect, '', '—');
    appendOption(homeContextSelect, '', '—');
    return;
  }
  for (const entry of models) {
    appendOption(homeModelSelect, entry.name, entry.name);
  }
  const selectedModel = models.some(
    (entry) => entry.name === settings.selected_model,
  )
    ? settings.selected_model
    : models[0].name;
  homeModelSelect.value = selectedModel;
  const entry = models.find((item) => item.name === selectedModel) ?? models[0];
  appendOption(homeEffortSelect, '', '不设置');
  for (const effort of entry.efforts) {
    appendOption(homeEffortSelect, effort, effort);
  }
  homeEffortSelect.value = entry.efforts.includes(settings.selected_effort)
    ? settings.selected_effort
    : '';
  for (const window of entry.context_windows) {
    appendOption(homeContextSelect, window, window);
  }
  homeContextSelect.value = entry.context_windows.includes(
    settings.selected_context_window,
  )
    ? settings.selected_context_window
    : defaultContextFor(entry);
}

async function refreshSettings(): Promise<void> {
  const settings = await invoke<Settings>('get_settings');
  currentSettings = settings;
  renderHomeControls();
  renderExportControls();
  updateGlobalStatus();
  updateActionButtons();
}

function persistSelection(): void {
  if (currentSettings === null) {
    return;
  }
  const snapshot = cloneSettings(currentSettings);
  saveQueue = saveQueue.then(async () => {
    try {
      await invoke<void>('save_settings', { settings: snapshot });
      await refreshSettings();
    } catch (error) {
      showToast(`保存模型参数失败：${errorMessage(error)}`, 'error');
      try {
        await refreshSettings();
      } catch {
        // Keep current UI state when re-reading settings also fails.
      }
    }
  });
}

// ---------- Path validation ----------

function showPathError(message: string): void {
  pathError.textContent = message;
  pathError.hidden = false;
  pathInput.classList.add('is-invalid');
  pathInput.setAttribute('aria-invalid', 'true');
}

function clearPathError(): void {
  pathError.textContent = '';
  pathError.hidden = true;
  pathInput.classList.remove('is-invalid');
  pathInput.removeAttribute('aria-invalid');
}

// ---------- Report export controls ----------

function renderExportControls(): void {
  const settings = currentSettings;
  const enabled = settings?.export_enabled ?? false;
  exportEnabledInput.checked = enabled;
  exportControls.hidden = !enabled;
  const isDir = inputPathKind === 'dir';
  exportDirInput.disabled = isDir;
  exportDirBrowseBtn.disabled = isDir;
  exportDirInput.placeholder = isDir
    ? '报告将自动保存在对应文件夹中'
    : '设置导出目录';
  exportDirInput.value = isDir ? '' : (settings?.export_dir ?? '');
  exportHint.textContent = isDir
    ? '文件夹输入时将自动保存审查报告到每篇论文所在文件夹。'
    : '仅导出审查报告到指定目录；report.json / llm_raw.txt 只留底不导出。';
}

async function refreshPathKind(): Promise<void> {
  const raw = pathInput.value.trim();
  const requestId = ++pathKindRequestId;
  if (raw.length === 0) {
    inputPathKind = 'missing';
    renderExportControls();
    return;
  }
  let kind: PathKind = 'missing';
  try {
    const result = await invoke<string>('path_kind', { path: raw });
    if (result === 'file' || result === 'dir') {
      kind = result;
    }
  } catch {
    kind = 'missing';
  }
  if (requestId !== pathKindRequestId) {
    return;
  }
  inputPathKind = kind;
  renderExportControls();
}

function schedulePathKindCheck(): void {
  if (pathKindTimer !== null) {
    window.clearTimeout(pathKindTimer);
  }
  pathKindTimer = window.setTimeout(() => {
    pathKindTimer = null;
    void refreshPathKind();
  }, 250);
}

// ---------- Progress band / steps / details ----------

function allStepNodes(): HTMLLIElement[] {
  return Array.from(stepsEl.querySelectorAll<HTMLLIElement>('li.step'));
}

function stepElement(key: StepKey): HTMLLIElement | null {
  for (const node of allStepNodes()) {
    if (node.dataset.step === key) {
      return node;
    }
  }
  return null;
}

function scrollActiveStepIntoBand(element: HTMLElement): void {
  if (stepsEl.scrollWidth <= stepsEl.clientWidth) {
    return;
  }
  const target =
    element.offsetLeft - (stepsEl.clientWidth - element.offsetWidth) / 2;
  const maxScroll = Math.max(0, stepsEl.scrollWidth - stepsEl.clientWidth);
  const left = Math.min(Math.max(0, target), maxScroll);
  if (typeof stepsEl.scrollTo === 'function') {
    stepsEl.scrollTo({ left, behavior: 'smooth' });
  } else {
    stepsEl.scrollLeft = left;
  }
}

function setStep(key: StepKey, state: StepState): boolean {
  const element = stepElement(key);
  if (element === null) {
    return false;
  }
  element.dataset.state = state;
  const dot = element.querySelector<HTMLSpanElement>('.step__dot');
  if (dot !== null) {
    if (state === 'done') {
      dot.innerHTML = icon('check', 10);
    } else if (state === 'error') {
      dot.innerHTML = icon('alert', 10);
    } else if (state === 'skip') {
      dot.innerHTML = icon('minus', 10);
    } else {
      dot.innerHTML = '';
    }
  }
  if (state === 'active') {
    scrollActiveStepIntoBand(element);
  }
  return true;
}

function createStepElement(
  key: StepKey,
  label: string,
  state: StepState,
): HTMLLIElement {
  const item = document.createElement('li');
  item.className = 'step';
  item.dataset.step = key;
  item.dataset.state = state;
  const labelEl = document.createElement('span');
  labelEl.className = 'step__label';
  labelEl.textContent = label;
  const dot = document.createElement('span');
  dot.className = 'step__dot';
  item.append(labelEl, dot);
  return item;
}

function resetBaseSteps(): void {
  stepsEl.replaceChildren(
    ...BASE_STEPS.map((step) =>
      createStepElement(step.key, step.label, 'pending'),
    ),
  );
  stepsEl.scrollLeft = 0;
}

function resetSteps(kind: RunKind): void {
  mergeStarted = false;
  resetBaseSteps();
  setStep('extract', 'pending');
  setStep('llm', kind === 'extract' ? 'skip' : 'pending');
  setStep('report', kind === 'extract' ? 'skip' : 'pending');
}

function hasDynamicBatchSteps(): boolean {
  return allStepNodes().some((node) => {
    const key = node.dataset.step ?? '';
    return key.startsWith('llm-') || key === 'merge';
  });
}

function findFirstPendingBatchKey(): StepKey | null {
  for (const node of allStepNodes()) {
    const key = node.dataset.step ?? '';
    if (!key.startsWith('llm-')) {
      continue;
    }
    const state = node.dataset.state;
    if (state !== 'done' && state !== 'error') {
      return key;
    }
  }
  return null;
}

function applyBatchPlan(total: number): void {
  const extractNode = stepElement('extract');
  const reportNode = stepElement('report');
  const fragment = document.createDocumentFragment();
  if (extractNode !== null) {
    fragment.appendChild(extractNode);
  }
  for (let index = 1; index <= total; index += 1) {
    fragment.appendChild(
      createStepElement(`llm-${index}`, `审查（${index}/${total}）`, 'pending'),
    );
  }
  fragment.appendChild(createStepElement('merge', '合并', 'pending'));
  if (reportNode !== null) {
    fragment.appendChild(reportNode);
  }
  stepsEl.replaceChildren(fragment);
  stepsEl.scrollLeft = 0;
}

function ensureSingleLlmStep(): void {
  const llmNode = stepElement('llm');
  if (llmNode !== null) {
    setStep('llm', 'active');
    return;
  }
  const extractState = (stepElement('extract')?.dataset.state ??
    'pending') as StepState;
  resetBaseSteps();
  if (extractState !== 'pending') {
    setStep('extract', extractState);
  }
  setStep('llm', 'active');
}

function markActiveStepError(): void {
  for (const node of allStepNodes()) {
    if (node.dataset.state === 'active') {
      setStep(node.dataset.step ?? '', 'error');
      return;
    }
  }
  const mergeNode = stepElement('merge');
  if (mergeNode !== null && mergeNode.dataset.state === 'pending') {
    setStep('merge', 'error');
  }
}

function finalizeSteps(failed: number, cancelled: boolean): void {
  for (const node of allStepNodes()) {
    if (node.dataset.state !== 'active') {
      continue;
    }
    const key = node.dataset.step ?? '';
    if (cancelled) {
      setStep(key, 'skip');
    } else if (failed > 0) {
      setStep(key, 'error');
    } else {
      setStep(key, 'done');
    }
  }
}

function parsePages(value: unknown): number[] {
  if (!Array.isArray(value)) {
    return [];
  }
  return value
    .map((item) => Number(item))
    .filter((item) => Number.isFinite(item));
}

function formatPageRanges(pages: number[]): string {
  const unique = Array.from(new Set(pages)).sort((a, b) => a - b);
  if (unique.length === 0) {
    return '';
  }
  const ranges: string[] = [];
  let start = unique[0];
  let prev = unique[0];
  for (const page of unique.slice(1)) {
    if (page === prev + 1) {
      prev = page;
      continue;
    }
    ranges.push(start === prev ? `${start}` : `${start}–${prev}`);
    start = page;
    prev = page;
  }
  ranges.push(start === prev ? `${start}` : `${start}–${prev}`);
  return `第 ${ranges.join('、')} 页`;
}

function formatBatchTarget(documentName: string, pages: number[]): string {
  const pagesDesc = formatPageRanges(pages);
  const parts: string[] = [];
  if (documentName.length > 0) {
    parts.push(documentName);
  }
  if (pagesDesc.length > 0) {
    parts.push(pagesDesc);
  }
  return parts.join(' ');
}

function batchPhaseLabel(phase: string): string {
  switch (phase) {
    case 'retry':
      return '加大预算重试';
    case 'split':
      return '二分降批';
    case 'salvage':
      return '容错抢救';
    case 'sub_batch':
      return '审查子批';
    default:
      return phase.length > 0 ? phase : '处理中';
  }
}

const DETAIL_ROWS: Array<[keyof RunDetails, string]> = [
  ['paper', '当前论文'],
  ['file', '抽取文件'],
  ['backend', '后端'],
  ['cache', '缓存命中'],
  ['pages', '页数'],
  ['model', '模型'],
  ['mode', '模式'],
  ['batch', '当前批次'],
  ['calls', '调用次数'],
  ['tokens', 'prompt/completion tokens'],
  ['elapsed', '耗时'],
];

function renderDetails(): void {
  detailsEl.replaceChildren();
  let count = 0;
  for (const [key, label] of DETAIL_ROWS) {
    const value = runDetails[key];
    if (value === undefined || value === '') {
      continue;
    }
    const row = document.createElement('div');
    row.className = 'detail';
    const dt = document.createElement('dt');
    dt.textContent = label;
    const dd = document.createElement('dd');
    dd.textContent = String(value);
    row.append(dt, dd);
    detailsEl.appendChild(row);
    count += 1;
  }
  detailsEl.hidden = count === 0;
  updateTipsPlaceholder();
}

function clearPerPaperDetails(): void {
  delete runDetails.paper;
  delete runDetails.file;
  delete runDetails.backend;
  delete runDetails.cache;
  delete runDetails.pages;
  delete runDetails.model;
  delete runDetails.mode;
  delete runDetails.batch;
  delete runDetails.calls;
  delete runDetails.tokens;
  renderDetails();
}

function formatElapsed(): string {
  const seconds = (Date.now() - runStartTime) / 1000;
  return `${seconds.toFixed(1)} 秒`;
}

function startElapsed(): void {
  stopElapsedTimer();
  runStartTime = Date.now();
  runDetails.elapsed = formatElapsed();
  renderDetails();
  elapsedTimer = window.setInterval(() => {
    runDetails.elapsed = formatElapsed();
    renderDetails();
  }, 500);
}

function stopElapsedTimer(): void {
  if (elapsedTimer !== null) {
    window.clearInterval(elapsedTimer);
    elapsedTimer = null;
  }
}

function stopElapsed(): void {
  stopElapsedTimer();
  if (runStartTime > 0) {
    runDetails.elapsed = formatElapsed();
    renderDetails();
  }
}

function hideReport(): void {
  reportView.hidden = true;
  reportEmpty.hidden = batchMode;
  reportBatchEmpty.hidden = !batchMode;
  copyReportBtn.hidden = true;
  currentReportDir = '';
  clearSelectedBatchRow();
}

function updateActionButtons(): void {
  const path = pathInput.value.trim();
  const hasPath = path.length > 0;
  const isPdf = hasPath && path.toLowerCase().endsWith('.pdf');
  const configured =
    currentSettings !== null && currentSettings.models.length > 0;
  reviewBtn.disabled = running || !hasPath || !configured;
  extractBtn.disabled = running || !isPdf;
  cancelBtn.disabled = !running;
  reviewBtn.title =
    reviewBtn.disabled && !running ? '需先选择路径并添加模型' : '';
  extractBtn.title =
    extractBtn.disabled && !running ? '仅解析文本需要单个 PDF 文件' : '';
}

function setRunning(value: boolean): void {
  running = value;
  updateGlobalStatus();
  updateActionButtons();
}

// ---------- Log console ----------

function prefixTone(prefix: string): string {
  if (prefix === '[事件]') {
    return 'info';
  }
  if (prefix === '[错误]') {
    return 'danger';
  }
  if (prefix === '[退出]') {
    return 'warning';
  }
  return 'muted';
}

function appendLogLine(raw: string): void {
  const line = document.createElement('div');
  line.className = 'log-line';
  const match = /^(\[[^\]]+\])\s*(.*)$/.exec(raw);
  if (match !== null) {
    const prefix = document.createElement('span');
    prefix.className = `log-prefix log-prefix--${prefixTone(match[1])}`;
    prefix.textContent = match[1];
    const body = document.createElement('span');
    body.className = 'log-text';
    body.textContent = match[2];
    line.append(prefix, body);
  } else {
    const body = document.createElement('span');
    body.className = 'log-text';
    body.textContent = raw;
    line.appendChild(body);
  }
  logPanel.appendChild(line);
  while (logPanel.childElementCount > MAX_LOG_LINES) {
    logPanel.firstElementChild?.remove();
  }
}

function appendLog(text: string): void {
  const lines = text
    .replace(/\r\n/g, '\n')
    .split('\n')
    .filter((line) => line.trim().length > 0);
  if (lines.length === 0) {
    return;
  }
  for (const line of lines) {
    appendLogLine(line);
  }
  logEmpty.hidden = logPanel.childElementCount > 0;
  if (logStick) {
    logPanel.scrollTop = logPanel.scrollHeight;
  }
  scrollBottomBtn.hidden = logStick;
}

function updateLogStick(): void {
  const nearBottom =
    logPanel.scrollTop + logPanel.clientHeight >=
    logPanel.scrollHeight - STICK_THRESHOLD;
  logStick = nearBottom;
  scrollBottomBtn.hidden = nearBottom;
}

// ---------- Tabs ----------

type TabName = 'report' | 'log';

function activateTab(name: TabName, focus = false): void {
  const isReport = name === 'report';
  tabReport.classList.toggle('tab--active', isReport);
  tabLog.classList.toggle('tab--active', !isReport);
  tabReport.setAttribute('aria-selected', String(isReport));
  tabLog.setAttribute('aria-selected', String(!isReport));
  tabReport.tabIndex = isReport ? 0 : -1;
  tabLog.tabIndex = isReport ? -1 : 0;
  panelReport.hidden = !isReport;
  panelLog.hidden = isReport;
  if (isReport) {
    reportScroll.scrollTop = 0;
  } else if (logStick) {
    logPanel.scrollTop = logPanel.scrollHeight;
  }
  if (focus) {
    (isReport ? tabReport : tabLog).focus();
  }
}

// ---------- Report ----------

async function showReport(dir: string, paperId: string): Promise<void> {
  try {
    const markdown = await invoke<string>('read_report_markdown', {
      reportDir: dir,
    });
    const fallbackId = dir.split(/[\\/]/).filter(Boolean).pop() ?? dir;
    reportIdEl.textContent = paperId.length > 0 ? paperId : fallbackId;
    reportDirEl.textContent = `报告目录：${dir}`;
    reportDirEl.title = dir;
    reportContentEl.innerHTML = renderReport(markdown);
    decorateReport(reportContentEl);
    const risk = extractRisk(markdown);
    if (risk !== null) {
      reportRiskEl.className = `badge badge--${risk.tone}`;
      reportRiskEl.textContent = risk.label;
      reportRiskEl.hidden = false;
    } else {
      reportRiskEl.hidden = true;
      reportRiskEl.textContent = '';
    }
    reportEmpty.hidden = true;
    reportBatchEmpty.hidden = true;
    reportView.hidden = false;
    currentReportDir = dir;
    copyReportBtn.hidden = false;
    activateTab('report');
    reportScroll.scrollTop = 0;
  } catch (error) {
    appendLog(`[错误] 读取报告失败：${errorMessage(error)}`);
  }
}

// ---------- Batch summary table ----------

function resetBatchState(): void {
  batchMode = false;
  batchRows = [];
  batchCurrentPaperId = '';
  batchTbody.replaceChildren();
  batchTableWrap.hidden = true;
  progressPaperNameEl.textContent = '';
  progressPaperNameEl.hidden = true;
  progressPaperNameEl.removeAttribute('title');
}

function ensureBatchRow(paperId: string): BatchRow {
  const existing = batchRows.find((item) => item.paperId === paperId);
  if (existing !== undefined) {
    return existing;
  }
  const rowEl = document.createElement('tr');
  rowEl.className = 'batch-row';
  rowEl.dataset.paperId = paperId;
  rowEl.dataset.state = 'pending';
  const nameCell = document.createElement('td');
  nameCell.className = 'batch-cell batch-cell--name';
  nameCell.textContent = paperId;
  const statusCell = document.createElement('td');
  statusCell.className = 'batch-cell batch-cell--status';
  const statusText = document.createElement('div');
  statusText.className = 'batch-status-text';
  statusText.textContent = '等待中';
  statusCell.appendChild(statusText);
  const reportCell = document.createElement('td');
  reportCell.className = 'batch-cell batch-cell--action';
  const reportBtn = document.createElement('button');
  reportBtn.type = 'button';
  reportBtn.className = 'btn btn--secondary btn--sm';
  reportBtn.innerHTML = icon('doc', 12) + '<span>显示报告</span>';
  reportBtn.disabled = true;
  reportCell.appendChild(reportBtn);
  const folderCell = document.createElement('td');
  folderCell.className = 'batch-cell batch-cell--action';
  const folderBtn = document.createElement('button');
  folderBtn.type = 'button';
  folderBtn.className = 'btn btn--secondary btn--sm';
  folderBtn.innerHTML = icon('folder', 12) + '<span>打开文件夹</span>';
  folderCell.appendChild(folderBtn);
  rowEl.append(nameCell, statusCell, reportCell, folderCell);
  batchTbody.appendChild(rowEl);
  const row: BatchRow = {
    paperId,
    name: paperId,
    sourceDir: '',
    status: '等待中',
    state: 'pending',
    reportDir: '',
    reportReady: false,
    rowEl,
    nameCell,
    statusText,
    reportBtn,
    folderBtn,
  };
  reportBtn.addEventListener('click', () => {
    void showBatchReport(row);
  });
  folderBtn.addEventListener('click', () => {
    void openBatchFolder(row);
  });
  batchRows.push(row);
  renderBatchRow(row);
  return row;
}

function renderBatchRow(row: BatchRow): void {
  row.rowEl.dataset.state = row.state;
  row.nameCell.textContent = row.name;
  row.nameCell.title = row.sourceDir.length > 0 ? row.sourceDir : row.name;
  row.statusText.textContent = row.status;
  row.statusText.title = row.status;
  row.statusText.scrollLeft = 0;
  row.reportBtn.disabled = !row.reportReady;
  row.reportBtn.title = row.reportReady ? '' : '该篇报告尚未写入';
  row.folderBtn.title = row.sourceDir;
}

function clearSelectedBatchRow(): void {
  for (const row of batchRows) {
    row.rowEl.removeAttribute('data-selected');
  }
}

function updateCurrentBatchStatus(
  status: string,
  state: BatchRowState,
): void {
  if (!batchMode || batchCurrentPaperId.length === 0) {
    return;
  }
  const row = ensureBatchRow(batchCurrentPaperId);
  row.status = status;
  row.state = state;
  renderBatchRow(row);
}

async function showBatchReport(row: BatchRow): Promise<void> {
  if (!row.reportReady || row.reportDir.length === 0) {
    return;
  }
  clearSelectedBatchRow();
  row.rowEl.dataset.selected = 'true';
  await showReport(row.reportDir, row.paperId);
}

async function openBatchFolder(row: BatchRow): Promise<void> {
  if (row.sourceDir.length === 0) {
    const message = `源文件夹尚未就绪：${row.paperId}`;
    showToast('打开文件夹失败：源文件夹尚未就绪', 'error');
    appendLog(`[错误] ${message}`);
    return;
  }
  try {
    await invoke<void>('open_folder', { path: row.sourceDir });
    appendLog(`[文件夹] 已打开：${row.sourceDir}`);
  } catch (error) {
    const message = errorMessage(error);
    showToast(`打开文件夹失败：${message}`, 'error');
    appendLog(`[错误] 打开文件夹失败：${message}`);
  }
}

// ---------- Run lifecycle ----------

async function startRun(kind: RunKind): Promise<void> {
  if (running) {
    return;
  }
  clearPathError();
  const rawPath = pathInput.value.trim();
  if (rawPath.length === 0) {
    showPathError('请输入论文路径');
    setStatusLine('请先输入或选择论文路径');
    appendLog('[提示] 路径不能为空');
    pathInput.focus();
    return;
  }
  if (kind === 'extract' && !rawPath.toLowerCase().endsWith('.pdf')) {
    showPathError('仅解析文本要求路径为 .pdf 文件');
    setStatusLine('解析仅支持单个 PDF 文件，请检查路径后缀');
    appendLog('[提示] 解析要求路径为 .pdf 文件');
    pathInput.focus();
    return;
  }
  runKind = kind;
  runFinishedSeen = false;
  lastRunError = '';
  lastRunSucceeded = false;
  runDetails = {};
  resetBatchState();
  resetSteps(kind);
  renderDetails();
  hideReport();
  setRunning(true);
  startElapsed();
  try {
    await saveQueue;
    if (kind === 'extract') {
      await invoke<void>('start_extract', { path: rawPath });
      setStatusLine('正在解析文本...');
    } else {
      await invoke<void>('start_review', { path: rawPath });
      setStatusLine('正在审查论文...');
    }
    appendLog(`[启动] ${kind === 'extract' ? '解析' : '审查'}：${rawPath}`);
  } catch (error) {
    setRunning(false);
    stopElapsed();
    const message = errorMessage(error);
    lastRunError = `启动失败：${message}`;
    lastRunSucceeded = false;
    updateGlobalStatus();
    setStatusLine(`启动失败：${message}`);
    appendLog(`[错误] 启动失败：${message}`);
  }
}

async function cancelRun(): Promise<void> {
  if (!running) {
    return;
  }
  try {
    await invoke<void>('cancel_run');
    appendLog('[取消] 已发送取消请求');
    setStatusLine('正在取消...');
  } catch (error) {
    const message = errorMessage(error);
    setStatusLine(`取消失败：${message}`);
    appendLog(`[错误] 取消失败：${message}`);
  }
}

async function handleRunEvent(payload: RunEventPayload): Promise<void> {
  const detail = formatEventDetail(payload);
  appendLog(`[事件] ${payload.event} ${detail}`.trimEnd());
  switch (payload.event) {
    case 'run_started': {
      const count = Number(payload.count ?? 0);
      resetBatchState();
      if (runKind === 'review' && count > 1) {
        batchMode = true;
        batchTableWrap.hidden = false;
        hideReport();
        const papers = Array.isArray(payload.papers) ? payload.papers : [];
        for (const item of papers) {
          const paperId = String(item ?? '');
          if (paperId.length > 0) {
            ensureBatchRow(paperId);
          }
        }
      }
      setStatusLine(`开始运行，共 ${count} 篇论文`);
      break;
    }
    case 'paper_started': {
      const paperId = String(payload.paper_id ?? '');
      const sourceName = String(payload.source_name ?? '').trim();
      const sourceDir = String(payload.source_dir ?? '').trim();
      if (runKind === 'review') {
        clearPerPaperDetails();
        resetSteps('review');
      }
      runDetails.paper = paperId;
      renderDetails();
      if (batchMode) {
        batchCurrentPaperId = paperId;
        const row = ensureBatchRow(paperId);
        if (sourceName.length > 0) {
          row.name = sourceName;
        }
        if (sourceDir.length > 0) {
          row.sourceDir = sourceDir;
        }
        row.status = `开始处理论文：${paperId}`;
        row.state = 'active';
        renderBatchRow(row);
        const displayName = row.name.length > 0 ? row.name : paperId;
        progressPaperNameEl.textContent = `— ${displayName}`;
        progressPaperNameEl.title = displayName;
        progressPaperNameEl.hidden = false;
      }
      setStatusLine(`开始处理论文：${paperId}`);
      break;
    }
    case 'extract_started': {
      const file = String(payload.file ?? '');
      runDetails.file = file;
      renderDetails();
      setStep('extract', 'active');
      updateCurrentBatchStatus(`正在抽取文本：${file}`, 'active');
      setStatusLine(`正在抽取文本：${file}`);
      break;
    }
    case 'extract_finished': {
      const file = String(payload.file ?? '');
      const backend = String(payload.backend ?? '');
      const cacheHit = Boolean(payload.cache_hit);
      const pages = Number(payload.pages ?? 0);
      const cacheText = cacheHit ? '缓存命中' : '缓存未命中';
      runDetails.file = file;
      runDetails.backend = backend;
      runDetails.cache = cacheText;
      runDetails.pages = pages;
      renderDetails();
      setStep('extract', 'done');
      if (runKind === 'extract') {
        setStep('llm', 'skip');
        setStep('report', 'skip');
      }
      const extractText = `抽取完成：${file}（后端 ${backend}，${cacheText}，${pages} 页）`;
      updateCurrentBatchStatus(extractText, 'active');
      setStatusLine(extractText);
      break;
    }
    case 'llm_started': {
      const model = String(payload.model ?? '');
      runDetails.model = model;
      renderDetails();
      const pendingBatchKey = findFirstPendingBatchKey();
      if (pendingBatchKey !== null) {
        setStep(pendingBatchKey, 'active');
      } else {
        setStep('llm', 'active');
      }
      updateCurrentBatchStatus(`正在准备 LLM 审查：模型 ${model}`, 'active');
      setStatusLine(`正在准备 LLM 审查：模型 ${model}`);
      break;
    }
    case 'llm_plan': {
      const mode = String(payload.mode ?? '');
      const batches = Number(payload.batches ?? 0);
      if (mode === 'map-reduce' && Number.isFinite(batches) && batches >= 1) {
        applyBatchPlan(Math.floor(batches));
        runDetails.mode = 'map-reduce';
        renderDetails();
        updateCurrentBatchStatus(
          `已规划分批审查：共 ${Math.floor(batches)} 批`,
          'active',
        );
        setStatusLine(`已规划分批审查：共 ${Math.floor(batches)} 批`);
      } else if (mode === 'single') {
        ensureSingleLlmStep();
        runDetails.mode = 'single';
        renderDetails();
        updateCurrentBatchStatus('采用单次审查模式', 'active');
        setStatusLine('采用单次审查模式');
      }
      break;
    }
    case 'batch_started': {
      const index = Number(payload.index ?? 0);
      const total = Number(payload.total ?? 0);
      const documentName = String(payload.document ?? '');
      const pages = parsePages(payload.pages);
      const target = formatBatchTarget(documentName, pages);
      const targetText = target.length > 0 ? `（${target}）` : '';
      runDetails.mode = 'map-reduce';
      runDetails.batch = `第 ${index}/${total} 批${targetText}`;
      renderDetails();
      setStep(`llm-${index}`, 'active');
      updateCurrentBatchStatus(
        `正在审查第 ${index}/${total} 批${targetText}`,
        'active',
      );
      setStatusLine(`正在审查第 ${index}/${total} 批${targetText}`);
      break;
    }
    case 'batch_progress': {
      const index = Number(payload.index ?? 0);
      const total = Number(payload.total ?? 0);
      const phase = String(payload.phase ?? '');
      const detail = String(payload.detail ?? '').trim();
      const batchKey = `llm-${index}`;
      const node = stepElement(batchKey);
      if (node !== null && node.dataset.state === 'pending') {
        setStep(batchKey, 'active');
      }
      if (detail.length > 0) {
        const hasBatchNo = detail.includes(`第 ${index}/${total} 批`);
        const text = hasBatchNo ? detail : `第 ${index}/${total} 批：${detail}`;
        updateCurrentBatchStatus(text, 'active');
        setStatusLine(text);
        runDetails.batch = detail;
      } else {
        const label = `第 ${index}/${total} 批（${batchPhaseLabel(phase)}）`;
        updateCurrentBatchStatus(label, 'active');
        setStatusLine(label);
        runDetails.batch = label;
      }
      renderDetails();
      break;
    }
    case 'batch_finished': {
      const index = Number(payload.index ?? 0);
      const total = Number(payload.total ?? 0);
      const status = String(payload.status ?? '');
      const issues = Number(payload.issues ?? 0);
      const batchKey = `llm-${index}`;
      let summary = '';
      if (status === 'cached') {
        setStep(batchKey, 'done');
        appendLog(
          `[提示] 第 ${index}/${total} 批命中批次缓存，未重复消耗 tokens`,
        );
        summary = `第 ${index}/${total} 批命中批次缓存（${issues} 条问题）`;
      } else if (status === 'salvaged') {
        setStep(batchKey, 'done');
        appendLog(
          `[提示] 第 ${index}/${total} 批经容错抢救保留部分内容，详见报告审查局限`,
        );
        summary = `第 ${index}/${total} 批容错抢救完成（${issues} 条问题，存在漏报风险）`;
      } else if (status === 'failed') {
        setStep(batchKey, 'error');
        appendLog(`[提示] 第 ${index}/${total} 批审查失败，继续后续批次`);
        summary = `第 ${index}/${total} 批审查失败，继续后续批次`;
      } else {
        setStep(batchKey, 'done');
        summary = `第 ${index}/${total} 批审查完成（${issues} 条问题）`;
      }
      runDetails.batch = summary;
      renderDetails();
      updateCurrentBatchStatus(summary, 'active');
      setStatusLine(summary);
      break;
    }
    case 'merge_started': {
      const total = Number(payload.total ?? 0);
      const succeeded = Number(payload.succeeded ?? 0);
      mergeStarted = true;
      setStep('merge', 'active');
      runDetails.batch = `合并中（成功 ${succeeded}/${total} 批）`;
      renderDetails();
      const mergeText = `正在合并各批次审查结果（成功 ${succeeded}/${total} 批）`;
      updateCurrentBatchStatus(mergeText, 'active');
      setStatusLine(mergeText);
      break;
    }
    case 'merge_finished': {
      const fallback = Boolean(payload.fallback);
      setStep('merge', 'done');
      runDetails.batch = fallback
        ? '合并完成（已采用规则兜底合并）'
        : '合并完成';
      renderDetails();
      const mergeDoneText = `合并完成${fallback ? '（已采用规则兜底合并）' : ''}`;
      updateCurrentBatchStatus(mergeDoneText, 'active');
      setStatusLine(mergeDoneText);
      break;
    }
    case 'llm_finished': {
      const mode = String(payload.mode ?? '');
      const calls = Number(payload.calls ?? 0);
      const promptTokens = Number(payload.prompt_tokens ?? 0);
      const completionTokens = Number(payload.completion_tokens ?? 0);
      runDetails.mode = mode;
      runDetails.calls = calls;
      runDetails.tokens = `${promptTokens} / ${completionTokens}`;
      renderDetails();
      if (hasDynamicBatchSteps()) {
        for (const node of allStepNodes()) {
          const key = node.dataset.step ?? '';
          const state = node.dataset.state;
          if (key.startsWith('llm-') && state !== 'done' && state !== 'error') {
            setStep(key, 'done');
          } else if (key === 'merge' && mergeStarted && state === 'active') {
            setStep('merge', 'done');
          }
        }
      } else {
        setStep('llm', 'done');
      }
      const llmDoneText =
        `LLM 审查完成（模式 ${mode}，调用 ${calls} 次，` +
        `prompt ${promptTokens} / completion ${completionTokens} tokens）`;
      updateCurrentBatchStatus(llmDoneText, 'active');
      setStatusLine(llmDoneText);
      break;
    }
    case 'report_written': {
      const paperId = String(payload.paper_id ?? '');
      const dir = String(payload.report_dir ?? '');
      setStep('report', 'done');
      setStatusLine(`报告已写入：${paperId}`);
      if (batchMode) {
        const row = ensureBatchRow(paperId);
        row.reportDir = dir;
        row.reportReady = true;
        row.status = `报告已写入：${paperId}`;
        row.state = 'done';
        renderBatchRow(row);
      } else {
        await showReport(dir, paperId);
      }
      break;
    }
    case 'report_exported': {
      const path = String(payload.path ?? '');
      setStatusLine(`报告已导出：${path}`);
      appendLog(`[提示] 报告已导出：${path}`);
      break;
    }
    case 'export_fallback': {
      const reason = String(payload.reason ?? '');
      const message = `导出失败（${reason}），报告已留底于留底目录`;
      setStatusLine(message);
      showToast('导出失败，报告已留底于留底目录', 'error');
      appendLog(`[警告] ${message}`);
      break;
    }
    case 'paper_finished': {
      const paperId = String(payload.paper_id ?? '');
      const status = String(payload.status ?? '');
      runDetails.paper = paperId;
      renderDetails();
      if (batchMode) {
        const row = batchRows.find((item) => item.paperId === paperId);
        if (row !== undefined) {
          const ok = status === 'ok';
          row.status = ok ? '报告已写入' : `论文处理完成：${status}`;
          row.state = ok ? 'done' : 'error';
          renderBatchRow(row);
        }
      }
      setStatusLine(`论文处理完成：${paperId}（${status}）`);
      break;
    }
    case 'paper_failed': {
      const paperId = String(payload.paper_id ?? '');
      const error = String(payload.error ?? '');
      const partial = payload.partial === true;
      runDetails.paper = paperId;
      renderDetails();
      if (batchMode) {
        const row = batchRows.find((item) => item.paperId === paperId);
        if (row !== undefined) {
          row.status = partial
            ? `部分审查完成（存在未覆盖页）：${error}`
            : `论文处理失败：${paperId}：${error}`;
          row.state = partial ? 'partial' : 'error';
          renderBatchRow(row);
        }
      }
      if (partial) {
        for (const node of allStepNodes()) {
          if (node.dataset.state === 'active') {
            setStep(node.dataset.step ?? '', 'done');
          }
        }
        lastRunError = `部分审查完成（存在未覆盖页）：${paperId}：${error}`;
        lastRunSucceeded = false;
        setStatusLine(lastRunError);
        appendLog(
          `[提示] 部分审查完成：${paperId}，已生成部分报告，失败详情见报告审查局限`,
        );
        break;
      }
      markActiveStepError();
      lastRunError = `论文处理失败：${paperId}：${error}`;
      lastRunSucceeded = false;
      setStatusLine(`论文处理失败：${paperId}：${error}`);
      appendLog(`[错误] 论文处理失败：${paperId}：${error}`);
      break;
    }
    case 'run_finished': {
      const ok = Number(payload.ok ?? 0);
      const failed = Number(payload.failed ?? 0);
      const cancelled = Boolean(payload.cancelled);
      const partialFailure =
        !cancelled && failed > 0 && lastRunError.includes('部分审查完成');
      runFinishedSeen = true;
      stopElapsed();
      finalizeSteps(failed, cancelled);
      if (batchMode && cancelled) {
        for (const row of batchRows) {
          if (row.state === 'active') {
            row.status = '已取消';
            row.state = 'error';
            renderBatchRow(row);
          }
        }
      }
      const suffix = cancelled ? '（已取消）' : '';
      if (partialFailure) {
        setStatusLine(
          `运行结束：部分审查完成，失败 ${failed} 篇（报告已生成，含未覆盖页）`,
        );
        lastRunSucceeded = false;
      } else {
        setStatusLine(`运行结束：成功 ${ok} 篇，失败 ${failed} 篇${suffix}`);
        if (cancelled) {
          lastRunError = '';
          lastRunSucceeded = false;
        } else if (failed > 0 || ok === 0) {
          lastRunError = `运行结束：成功 ${ok} 篇，失败 ${failed} 篇`;
          lastRunSucceeded = false;
        } else {
          lastRunError = '';
          lastRunSucceeded = true;
        }
      }
      setRunning(false);
      updateGlobalStatus();
      break;
    }
    default:
      break;
  }
}

function handleRunExit(payload: RunExitPayload): void {
  setRunning(false);
  stopElapsed();
  appendLog(
    `[退出] 类型=${payload.kind} 退出码=${payload.code} 已取消=${String(
      payload.cancelled,
    )}`,
  );
  const cancelledText = payload.cancelled ? '（已取消）' : '';
  const partialExit =
    !payload.cancelled &&
    payload.code !== 0 &&
    lastRunError.includes('部分审查完成');
  setStatusLine(
    partialExit
      ? `进程已退出：退出码 ${payload.code}（部分审查完成，报告已生成，含未覆盖页）`
      : `进程已退出：退出码 ${payload.code}${cancelledText}`,
  );
  if (!runFinishedSeen) {
    finalizeSteps(payload.code === 0 ? 0 : 1, payload.cancelled);
  }
  if (payload.cancelled) {
    lastRunError = '';
    lastRunSucceeded = false;
  } else if (payload.code === 0) {
    lastRunError = '';
    lastRunSucceeded = true;
  } else if (partialExit) {
    lastRunSucceeded = false;
  } else {
    lastRunError = `进程退出码 ${payload.code}`;
    lastRunSucceeded = false;
  }
  updateGlobalStatus();
  if (
    payload.kind === 'extract' &&
    payload.code === 0 &&
    !payload.cancelled
  ) {
    showToast('解析完成', 'success');
  }
}

async function setupListeners(): Promise<void> {
  await listen<RunEventPayload>('run-event', (payload) => {
    void handleRunEvent(payload);
  });
  await listen<string>('run-log', (payload) => {
    appendLog(payload);
  });
  await listen<RunExitPayload>('run-exit', (payload) => {
    handleRunExit(payload);
  });
}

// ---------- Settings modal ----------

function showSettingsError(message: string): void {
  settingsError.textContent = message;
  settingsError.hidden = false;
}

function hideSettingsError(): void {
  settingsError.textContent = '';
  settingsError.hidden = true;
}

function showMaxTokensError(message: string): void {
  maxTokensError.textContent = message;
  maxTokensError.hidden = false;
  maxTokensInput.classList.add('is-invalid');
  maxTokensInput.setAttribute('aria-invalid', 'true');
}

function clearMaxTokensError(): void {
  maxTokensError.textContent = '';
  maxTokensError.hidden = true;
  maxTokensInput.classList.remove('is-invalid');
  maxTokensInput.removeAttribute('aria-invalid');
}

function validateMaxTokensField(): boolean {
  const raw = maxTokensInput.value.trim();
  const valid =
    raw.length === 0 ||
    (/^\d+$/.test(raw) &&
      Number.isSafeInteger(Number(raw)) &&
      Number(raw) > 0);
  if (valid) {
    clearMaxTokensError();
    return true;
  }
  showMaxTokensError('max_tokens 须留空或填写正整数（如 16000）');
  return false;
}

function showModelFormError(message: string): void {
  modelFormError.textContent = message;
  modelFormError.hidden = false;
}

function hideModelFormError(): void {
  modelFormError.textContent = '';
  modelFormError.hidden = true;
}

const LOCKED_TEXT = '已通过证书进行配置';

function updateSecretToggle(
  input: HTMLInputElement,
  button: HTMLButtonElement,
): void {
  const visible = input.type === 'text';
  const label = visible ? '隐藏密钥' : '显示密钥';
  button.innerHTML = icon(visible ? 'eyeOff' : 'eye', 16);
  button.setAttribute('aria-label', label);
  button.title = label;
}

function updateApiKeyToggle(): void {
  updateSecretToggle(apiKeyInput, apiKeyToggle);
  updateSecretToggle(mineruTokenInput, mineruTokenToggle);
  updateSecretToggle(paddleKeyInput, paddleKeyToggle);
}

function setOcrAdvancedExpanded(expanded: boolean): void {
  ocrAdvancedPanel.hidden = !expanded;
  ocrAdvancedToggle.setAttribute('aria-expanded', String(expanded));
}

function applyLockedField(
  input: HTMLInputElement,
  locked: boolean,
  value: string,
  unlockedType: 'text' | 'password',
): void {
  input.disabled = locked;
  input.classList.toggle('is-locked', locked);
  if (locked) {
    input.type = 'text';
    input.value = LOCKED_TEXT;
  } else {
    input.type = unlockedType;
    input.value = value;
  }
}

function applyCertState(settings: Settings): void {
  certLocked = settings.cert_installed;
  certBadge.hidden = !certLocked;
  certImportBtn.hidden = certLocked;
  certUninstallBtn.hidden = !certLocked;
  certHint.textContent = certLocked
    ? '已通过证书进行配置；如需手动修改，请先卸载证书。'
    : '导入分发的 .cert 证书可自动完成 LLM 与 OCR 配置。';
  applyLockedField(baseUrlInput, certLocked, settings.base_url, 'text');
  applyLockedField(apiKeyInput, certLocked, settings.api_key, 'password');
  applyLockedField(
    mineruTokenInput,
    certLocked,
    settings.ocr.mineru.token,
    'password',
  );
  applyLockedField(
    paddleKeyInput,
    certLocked,
    settings.ocr.paddleocr.api_key,
    'password',
  );
  applyLockedField(
    paddleUrlInput,
    certLocked,
    settings.ocr.paddleocr.url,
    'text',
  );
  applyLockedField(
    paddleModelInput,
    certLocked,
    settings.ocr.paddleocr.model,
    'text',
  );
  apiKeyToggle.disabled = certLocked;
  mineruTokenToggle.disabled = certLocked;
  paddleKeyToggle.disabled = certLocked;
  updateApiKeyToggle();
  ocrModeSelect.value = settings.ocr.mode;
  ocrProviderSelect.value = settings.ocr.cloud_provider;
  ocrFallbackSelect.value = settings.ocr.fallback_provider;
}

function createPills(values: string[], emptyText: string): HTMLElement {
  if (values.length === 0) {
    const none = document.createElement('span');
    none.className = 'model-table__none';
    none.textContent = emptyText;
    return none;
  }
  const group = document.createElement('span');
  group.className = 'pill-group';
  for (const value of values) {
    const pill = document.createElement('span');
    pill.className = 'pill';
    pill.textContent = value;
    group.appendChild(pill);
  }
  return group;
}

function deleteModalModel(name: string): void {
  modalModels = modalModels.filter((entry) => entry.name !== name);
  if (modalSelectedModel === name) {
    if (modalModels.length > 0) {
      const next = modalModels[0];
      modalSelectedModel = next.name;
      modalSelectedEffort = '';
      modalSelectedContext = defaultContextFor(next);
    } else {
      modalSelectedModel = '';
      modalSelectedEffort = '';
      modalSelectedContext = '';
    }
  }
  renderModelsTable();
}

function renderModelsTable(): void {
  modelsTbody.replaceChildren();
  if (modalModels.length === 0) {
    const row = document.createElement('tr');
    const cell = document.createElement('td');
    cell.colSpan = 4;
    cell.className = 'model-table__empty';
    cell.textContent = '尚未添加模型，点击右上角「添加模型」';
    row.appendChild(cell);
    modelsTbody.appendChild(row);
    return;
  }
  for (const entry of modalModels) {
    const row = document.createElement('tr');

    const nameCell = document.createElement('td');
    const nameChip = document.createElement('span');
    nameChip.className = 'chip chip--mono';
    nameChip.textContent = entry.name;
    nameCell.appendChild(nameChip);

    const effortCell = document.createElement('td');
    effortCell.appendChild(createPills(entry.efforts, '无'));

    const contextCell = document.createElement('td');
    contextCell.appendChild(createPills(entry.context_windows, '无'));

    const actionCell = document.createElement('td');
    actionCell.className = 'model-table__actions';
    const editBtn = document.createElement('button');
    editBtn.type = 'button';
    editBtn.className = 'icon-btn';
    editBtn.setAttribute('aria-label', `编辑模型 ${entry.name}`);
    editBtn.title = `编辑模型 ${entry.name}`;
    editBtn.innerHTML = icon('pencil', 14);
    editBtn.addEventListener('click', () => {
      openModelModal(entry.name);
    });
    const deleteBtn = document.createElement('button');
    deleteBtn.type = 'button';
    deleteBtn.className = 'icon-btn icon-btn--danger';
    deleteBtn.setAttribute('aria-label', `删除模型 ${entry.name}`);
    deleteBtn.title = `删除模型 ${entry.name}`;
    deleteBtn.innerHTML = icon('trash', 14);
    deleteBtn.addEventListener('click', () => {
      deleteModalModel(entry.name);
    });
    actionCell.append(editBtn, deleteBtn);

    row.append(nameCell, effortCell, contextCell, actionCell);
    modelsTbody.appendChild(row);
  }
}

function renderChipGroup(
  container: HTMLElement,
  options: readonly string[],
  selected: Set<string>,
): void {
  container.replaceChildren();
  for (const value of options) {
    const chip = document.createElement('label');
    chip.className = 'chip-check';
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.className = 'chip-check__input';
    checkbox.value = value;
    checkbox.checked = selected.has(value);
    checkbox.addEventListener('change', () => {
      if (checkbox.checked) {
        selected.add(value);
      } else {
        selected.delete(value);
      }
    });
    const check = document.createElement('span');
    check.className = 'chip-check__check';
    check.innerHTML = icon('check', 10);
    const text = document.createElement('span');
    text.textContent = value;
    chip.append(checkbox, check, text);
    container.appendChild(chip);
  }
}

function setAdvancedExpanded(expanded: boolean): void {
  advancedPanel.hidden = !expanded;
  advancedToggle.setAttribute('aria-expanded', String(expanded));
}

function resetModelForm(entry: ModelEntry | null): void {
  editingModelName = entry?.name ?? null;
  modelNameInput.value = entry?.name ?? '';
  modelFormEfforts = new Set(entry?.efforts ?? []);
  const contexts = entry?.context_windows ?? [DEFAULT_CONTEXT_WINDOW];
  modelFormContexts = new Set(
    contexts.length > 0 ? contexts : [DEFAULT_CONTEXT_WINDOW],
  );
  renderChipGroup(modelEffortsGroup, ALL_EFFORTS, modelFormEfforts);
  renderChipGroup(modelContextGroup, CONTEXT_WINDOWS, modelFormContexts);
  const isDefaultContext =
    modelFormContexts.size === 1 && modelFormContexts.has(DEFAULT_CONTEXT_WINDOW);
  setAdvancedExpanded(entry !== null && !isDefaultContext);
  hideModelFormError();
}

function openModelModal(editName: string | null): void {
  const entry =
    editName === null
      ? null
      : (modalModels.find((item) => item.name === editName) ?? null);
  modelModalTitle.textContent = entry === null ? '添加模型' : '编辑模型';
  resetModelForm(entry);
  modelModalOpener =
    document.activeElement instanceof HTMLElement
      ? document.activeElement
      : addModelBtn;
  modelModal.hidden = false;
  modelNameInput.focus();
}

function closeModelModal(): void {
  modelModal.hidden = true;
  editingModelName = null;
  hideModelFormError();
  const opener = modelModalOpener ?? addModelBtn;
  modelModalOpener = null;
  if (!settingsModal.hidden) {
    if (settingsModal.contains(opener)) {
      opener.focus();
    } else {
      addModelBtn.focus();
    }
  }
}

function clearModelForm(): void {
  resetModelForm(null);
  modelNameInput.focus();
}

function saveModelForm(): void {
  const name = modelNameInput.value.trim();
  if (name.length === 0) {
    showModelFormError('请输入模型代号（model-name）');
    modelNameInput.focus();
    return;
  }
  const adding = editingModelName === null;
  const original = editingModelName;
  const duplicate = modalModels.some(
    (entry) => entry.name === name && (adding || entry.name !== original),
  );
  if (duplicate) {
    showModelFormError(`模型「${name}」已存在`);
    modelNameInput.focus();
    return;
  }
  const contexts = CONTEXT_WINDOWS.filter((item) => modelFormContexts.has(item));
  const context_windows =
    contexts.length > 0 ? [...contexts] : [DEFAULT_CONTEXT_WINDOW];
  const efforts = ALL_EFFORTS.filter((item) => modelFormEfforts.has(item));
  const entry: ModelEntry = {
    name,
    efforts: [...efforts],
    context_windows,
  };
  if (adding) {
    modalModels.push(entry);
  } else {
    const index = modalModels.findIndex((item) => item.name === original);
    if (index >= 0) {
      modalModels[index] = entry;
    } else {
      modalModels.push(entry);
    }
    if (modalSelectedModel === original) {
      modalSelectedModel = name;
    }
  }
  if (
    modalSelectedModel.length === 0 ||
    !modalModels.some((item) => item.name === modalSelectedModel)
  ) {
    modalSelectedModel = entry.name;
  }
  const selectedEntry =
    modalModels.find((item) => item.name === modalSelectedModel) ?? entry;
  if (!selectedEntry.efforts.includes(modalSelectedEffort)) {
    modalSelectedEffort = '';
  }
  if (!selectedEntry.context_windows.includes(modalSelectedContext)) {
    modalSelectedContext = defaultContextFor(selectedEntry);
  }
  renderModelsTable();
  closeModelModal();
}

function applySettingsToModal(settings: Settings): void {
  currentSettings = settings;
  modalModels = settings.models.map(cloneModelEntry);
  modalSelectedModel = settings.selected_model;
  modalSelectedEffort = settings.selected_effort;
  modalSelectedContext = settings.selected_context_window;
  renderModelsTable();
  applyCertState(settings);
  visionEnabledInput.checked = settings.vision_enabled;
  visionDpiSelect.value = VISION_DPIS.includes(settings.vision_dpi)
    ? String(settings.vision_dpi)
    : String(DEFAULT_VISION_DPI);
  forensicsEnabledInput.checked = settings.forensics_enabled;
  forensicsVisionBaseUrlInput.value = settings.forensics_vision_base_url;
  forensicsVisionModelInput.value = settings.forensics_vision_model;
  maxTokensInput.value = settings.max_tokens;
  clearMaxTokensError();
  cacheDirInput.value = settings.cache_dir;
  renderHomeControls();
  updateGlobalStatus();
  updateActionButtons();
}

function buildSettingsFromModal(): Settings {
  const base = currentSettings;
  const locked = certLocked && base !== null;
  const baseOcr = base?.ocr;
  const cacheDir = cacheDirInput.value.trim();
  const baseCacheDir = base?.cache_dir ?? '';
  const cacheChanged = base === null || cacheDir !== baseCacheDir;
  const cacheDirPrompted =
    base === null
      ? true
      : cacheChanged || cacheDir.length > 0 || base.cache_dir_prompted;
  const ocr: OcrConfig = {
    mode: ocrModeSelect.value,
    cloud_provider: ocrProviderSelect.value,
    fallback_provider: ocrFallbackSelect.value,
    mineru: {
      token: locked
        ? (baseOcr?.mineru.token ?? '')
        : mineruTokenInput.value,
    },
    paddleocr: {
      api_key: locked
        ? (baseOcr?.paddleocr.api_key ?? '')
        : paddleKeyInput.value,
      url: locked
        ? (baseOcr?.paddleocr.url ?? '')
        : paddleUrlInput.value.trim(),
      model: locked
        ? (baseOcr?.paddleocr.model ?? '')
        : paddleModelInput.value.trim(),
    },
  };
  return {
    base_url: locked ? (base?.base_url ?? '') : baseUrlInput.value.trim(),
    api_key: locked ? (base?.api_key ?? '') : apiKeyInput.value,
    models: modalModels.map(cloneModelEntry),
    selected_model: modalSelectedModel,
    selected_effort: modalSelectedEffort,
    selected_context_window: modalSelectedContext,
    max_tokens: maxTokensInput.value.trim(),
    ocr,
    vision_enabled: visionEnabledInput.checked,
    vision_dpi: Number(visionDpiSelect.value),
    forensics_enabled: forensicsEnabledInput.checked,
    forensics_vision_base_url: forensicsVisionBaseUrlInput.value.trim(),
    forensics_vision_model: forensicsVisionModelInput.value.trim(),
    cert_installed: base?.cert_installed ?? false,
    cache_dir: cacheDir,
    cache_dir_prompted: cacheDirPrompted,
    export_enabled: base?.export_enabled ?? false,
    export_dir: base?.export_dir ?? '',
  };
}

async function loadRetentionDir(): Promise<void> {
  try {
    retentionDir = await invoke<string>('get_reports_dir');
    retentionDirInput.value = retentionDir;
    retentionDirInput.title = retentionDir;
  } catch (error) {
    retentionDirInput.value = '%APPDATA%\\paper-ethical-reviewer\\reports';
    appendLog(`[错误] 读取报告留底目录失败：${errorMessage(error)}`);
  }
}

async function openRetentionFolder(): Promise<void> {
  try {
    if (retentionDir.length === 0) {
      await loadRetentionDir();
    }
    if (retentionDir.length === 0) {
      throw new Error('留底目录不可用');
    }
    await invoke<void>('open_folder', { path: retentionDir });
    appendLog(`[设置] 已打开留底目录：${retentionDir}`);
  } catch (error) {
    const message = errorMessage(error);
    showToast(`打开文件夹失败：${message}`, 'error');
    appendLog(`[错误] 打开文件夹失败：${message}`);
  }
}

function activateSettingsTab(index: number, focus = false): void {
  const count = settingsTabs.length;
  const next = ((index % count) + count) % count;
  activeSettingsTab = next;
  settingsTabs.forEach((tab, tabIndex) => {
    const active = tabIndex === next;
    tab.classList.toggle('settings-tab--active', active);
    tab.setAttribute('aria-selected', String(active));
    tab.tabIndex = active ? 0 : -1;
  });
  settingsPanels.forEach((panel, panelIndex) => {
    panel.hidden = panelIndex !== next;
  });
  if (settingsPanelsEl !== null) {
    settingsPanelsEl.scrollTop = 0;
  }
  if (focus) {
    settingsTabs[next].focus();
  }
}

async function openSettings(tabIndex = 0): Promise<void> {
  if (!settingsModal.hidden) {
    activateSettingsTab(tabIndex);
    return;
  }
  hideSettingsError();
  try {
    const settings = await invoke<Settings>('get_settings');
    void loadRetentionDir();
    applySettingsToModal(settings);
    setOcrAdvancedExpanded(
      settings.ocr.paddleocr.url.length > 0 ||
        settings.ocr.paddleocr.model.length > 0,
    );
    modelModal.hidden = true;
    if (tabIndex === ABOUT_TAB_INDEX) {
      void refreshAboutVersion();
      renderUpdateUi(getUpdateState());
    }
    settingsOpener =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : settingsBtn;
    activateSettingsTab(tabIndex);
    settingsModal.hidden = false;
    if (certLocked && tabIndex === 0) {
      certUninstallBtn.focus();
    } else {
      settingsTabs[activeSettingsTab].focus();
    }
  } catch (error) {
    const message = errorMessage(error);
    setStatusLine(`读取设置失败：${message}`);
    appendLog(`[错误] 读取设置失败：${message}`);
  }
}

function closeSettings(): void {
  modelModal.hidden = true;
  editingModelName = null;
  tutorialModal.hidden = true;
  tutorialOpener = null;
  baseUrlInput.value = '';
  apiKeyInput.value = '';
  mineruTokenInput.value = '';
  paddleKeyInput.value = '';
  maxTokensInput.value = '';
  clearMaxTokensError();
  cacheDirInput.value = '';
  retentionDirInput.value = '';
  apiKeyInput.type = 'password';
  mineruTokenInput.type = 'password';
  paddleKeyInput.type = 'password';
  updateApiKeyToggle();
  hideSettingsError();
  settingsModal.hidden = true;
  const opener = settingsOpener ?? settingsBtn;
  settingsOpener = null;
  opener.focus();
}

async function handleImportCertificate(): Promise<void> {
  hideSettingsError();
  try {
    const selected = await openDialog({
      multiple: false,
      filters: [{ name: '证书文件', extensions: ['cert'] }],
    });
    if (selected === null) {
      return;
    }
    certImportBtn.disabled = true;
    const updated = await invoke<Settings>('import_certificate', {
      path: selected,
    });
    applySettingsToModal(updated);
    showToast('证书已导入', 'success');
    appendLog('[证书] 已导入证书，配置已锁定');
    certUninstallBtn.focus();
  } catch (error) {
    const message = errorMessage(error);
    showSettingsError(`导入证书失败：${message}`);
    showToast(`导入证书失败：${message}`, 'error');
    appendLog(`[错误] 导入证书失败：${message}`);
  } finally {
    certImportBtn.disabled = false;
  }
}

async function handleUninstallCertificate(): Promise<void> {
  hideSettingsError();
  const confirmed = window.confirm(
    '确定卸载证书吗？卸载后将解除配置锁定，当前配置值会保留为可编辑草稿。',
  );
  if (!confirmed) {
    return;
  }
  try {
    certUninstallBtn.disabled = true;
    const updated = await invoke<Settings>('uninstall_certificate');
    applySettingsToModal(updated);
    showToast('证书已卸载，当前值已保留为可编辑草稿', 'success');
    appendLog('[证书] 已卸载证书，配置已解锁');
    activateSettingsTab(1);
    baseUrlInput.focus();
  } catch (error) {
    const message = errorMessage(error);
    showSettingsError(`卸载证书失败：${message}`);
    showToast(`卸载证书失败：${message}`, 'error');
    appendLog(`[错误] 卸载证书失败：${message}`);
  } finally {
    certUninstallBtn.disabled = false;
  }
}

async function saveSettings(): Promise<void> {
  hideSettingsError();
  if (!validateMaxTokensField()) {
    activateSettingsTab(1);
    maxTokensInput.focus();
    return;
  }
  const settings = buildSettingsFromModal();
  settingsSaveBtn.disabled = true;
  settingsSaveBtn.classList.add('is-loading');
  if (saveSpinner !== null) {
    saveSpinner.hidden = false;
  }
  try {
    await invoke<void>('save_settings', { settings });
    closeSettings();
    showToast('设置已保存', 'success');
    appendLog('[设置] 已保存');
    try {
      await refreshSettings();
    } catch (error) {
      appendLog(`[错误] 刷新设置失败：${errorMessage(error)}`);
    }
  } catch (error) {
    showSettingsError(errorMessage(error));
  } finally {
    settingsSaveBtn.disabled = false;
    settingsSaveBtn.classList.remove('is-loading');
    if (saveSpinner !== null) {
      saveSpinner.hidden = true;
    }
  }
}

// ---------- First-launch cache directory modal ----------

function showCacheDirModalError(message: string): void {
  cacheDirModalError.textContent = message;
  cacheDirModalError.hidden = false;
}

function hideCacheDirModalError(): void {
  cacheDirModalError.textContent = '';
  cacheDirModalError.hidden = true;
}

function updateFirstCacheConfirmState(): void {
  firstCacheDirConfirmBtn.disabled =
    cacheDirPromptSaving || firstCacheDirInput.value.trim().length === 0;
}

function setFirstCacheBusy(busy: boolean): void {
  cacheDirPromptSaving = busy;
  firstCacheDirBrowseBtn.disabled = busy;
  firstCacheDirDefaultBtn.disabled = busy;
  updateFirstCacheConfirmState();
}

function promptCacheDirIfNeeded(): void {
  const settings = currentSettings;
  if (settings === null || settings.cache_dir_prompted) {
    return;
  }
  hideCacheDirModalError();
  firstCacheDirInput.value = settings.cache_dir;
  updateFirstCacheConfirmState();
  cacheDirModal.hidden = false;
  firstCacheDirInput.focus();
}

async function browseCacheDir(input: HTMLInputElement): Promise<void> {
  try {
    const selected = await openDialog({
      directory: true,
      multiple: false,
      title: '选择缓存目录',
    });
    if (selected !== null) {
      input.value = selected;
      if (input === firstCacheDirInput) {
        hideCacheDirModalError();
        updateFirstCacheConfirmState();
      }
    }
  } catch (error) {
    const message = errorMessage(error);
    if (input === firstCacheDirInput) {
      showCacheDirModalError(`打开文件夹对话框失败：${message}`);
    }
    appendLog(`[错误] 打开文件夹对话框失败：${message}`);
  }
}

async function persistCacheDirChoice(cacheDir: string): Promise<void> {
  if (cacheDirPromptSaving) {
    return;
  }
  setFirstCacheBusy(true);
  hideCacheDirModalError();
  try {
    const latest = await invoke<Settings>('get_settings');
    const next = cloneSettings(latest);
    next.cache_dir = cacheDir;
    next.cache_dir_prompted = true;
    await invoke<void>('save_settings', { settings: next });
    currentSettings = next;
    firstCacheDirInput.value = cacheDir;
    cacheDirInput.value = cacheDir;
    cacheDirModal.hidden = true;
    setFirstCacheBusy(false);
    appendLog(
      cacheDir.length > 0
        ? `[设置] 缓存目录已设置为：${cacheDir}`
        : '[设置] 已选择使用系统默认缓存目录',
    );
    showToast(
      cacheDir.length > 0 ? '缓存目录已保存' : '将使用系统默认缓存目录',
      'success',
    );
    try {
      await refreshSettings();
    } catch (error) {
      appendLog(`[错误] 刷新设置失败：${errorMessage(error)}`);
    }
  } catch (error) {
    setFirstCacheBusy(false);
    showCacheDirModalError(`保存缓存目录失败：${errorMessage(error)}`);
    appendLog(`[错误] 保存缓存目录失败：${errorMessage(error)}`);
  }
}

// ---------- Tutorial modal ----------

function activateTutorialTab(index: number, focus = false): void {
  const count = tutorialTabs.length;
  const next = ((index % count) + count) % count;
  activeTutorialTab = next;
  tutorialTabs.forEach((tab, tabIndex) => {
    const active = tabIndex === next;
    tab.classList.toggle('tutorial-tab--active', active);
    tab.setAttribute('aria-selected', String(active));
    tab.tabIndex = active ? 0 : -1;
  });
  tutorialPanels.forEach((panel, panelIndex) => {
    panel.hidden = panelIndex !== next;
  });
  if (focus) {
    tutorialTabs[next].focus();
  }
}

function openTutorial(): void {
  tutorialOpener =
    document.activeElement instanceof HTMLElement
      ? document.activeElement
      : settingsTutorialLink;
  activateTutorialTab(0);
  tutorialModal.hidden = false;
  tutorialTabs[activeTutorialTab].focus();
}

function closeTutorial(): void {
  if (tutorialModal.hidden) {
    return;
  }
  tutorialModal.hidden = true;
  const opener = tutorialOpener ?? settingsTutorialLink;
  tutorialOpener = null;
  opener.focus();
}

// ---------- Usage guide modal ----------

const GUIDE_SHOTS: Record<string, string> = {
  'simple-input': guideSimpleInput,
  'simple-running': guideSimpleRunning,
  'simple-report': guideSimpleReport,
  'simple-export-log': guideSimpleExportLog,
  'classic-locked': guideClassicLocked,
  'classic-report': guideClassicReport,
  'classic-export-log': guideClassicExportLog,
  'batch-running': guideBatchRunning,
  'batch-final': guideBatchFinal,
  'batch-report-p1': guideBatchReportP1,
  'batch-report-p3': guideBatchReportP3,
  'batch-open-folder': guideBatchFolderLog,
};

function mountGuideShots(): void {
  const images =
    guideModal.querySelectorAll<HTMLImageElement>('img[data-guide-shot]');
  for (const image of images) {
    const key = image.dataset.guideShot ?? '';
    const src = GUIDE_SHOTS[key];
    if (src !== undefined) {
      image.src = src;
    }
  }
}

function activateGuideTab(index: number, focus = false): void {
  const count = guideTabs.length;
  const next = ((index % count) + count) % count;
  activeGuideTab = next;
  guideTabs.forEach((tab, tabIndex) => {
    const active = tabIndex === next;
    tab.classList.toggle('guide-tab--active', active);
    tab.setAttribute('aria-selected', String(active));
    tab.tabIndex = active ? 0 : -1;
  });
  guidePanels.forEach((panel, panelIndex) => {
    panel.hidden = panelIndex !== next;
  });
  guidePanelsEl.scrollTop = 0;
  if (focus) {
    guideTabs[next].focus();
  }
}

function openGuide(): void {
  if (!guideModal.hidden) {
    return;
  }
  guideOpener =
    document.activeElement instanceof HTMLElement
      ? document.activeElement
      : guideBtn;
  activateGuideTab(0);
  guideModal.hidden = false;
  guideTabs[activeGuideTab].focus();
}

function closeGuide(): void {
  if (guideModal.hidden) {
    return;
  }
  guideModal.hidden = true;
  const opener = guideOpener ?? guideBtn;
  guideOpener = null;
  opener.focus();
}

// ---------- About tab & update check (ADR-0022) ----------

async function refreshAboutVersion(): Promise<void> {
  try {
    const version = await getLocalVersion();
    aboutVersionEl.textContent = `v${version}`;
  } catch (error) {
    appendLog(`[错误] 读取版本失败：${errorMessage(error)}`);
  }
}

function renderUpdateUi(result: UpdateResult): void {
  const checking = result.status === 'checking';
  checkUpdateBtn.disabled = checking;
  checkUpdateBtn.textContent = checking ? '检查中…' : '检查更新';
  updateLink.hidden = result.status !== 'update-available';
  const latest = result.latest;
  switch (result.status) {
    case 'idle':
      latestVersionLine.textContent = '最新版本：尚未检查';
      break;
    case 'checking':
      latestVersionLine.textContent = '检查中…';
      break;
    case 'uptodate':
      latestVersionLine.textContent =
        `最新版本：${latest?.version ?? '—'}（已是最新版本）`;
      break;
    case 'update-available':
      latestVersionLine.textContent =
        `最新版本：${latest?.version ?? '—'}（有新版本可用）`;
      break;
    case 'error':
      latestVersionLine.textContent = '检查更新失败，请检查网络后重试';
      break;
  }
  const settled =
    latest !== null &&
    (result.status === 'uptodate' || result.status === 'update-available');
  if (settled && latest !== null) {
    const notes = latest.notes.trim();
    releaseNotesEl.innerHTML = notes.length > 0 ? renderReport(latest.notes) : '';
    releaseNotesEl.hidden = notes.length === 0;
    downloadReleaseLink.hidden = false;
  } else if (result.status === 'error') {
    releaseNotesEl.hidden = true;
    releaseNotesEl.replaceChildren();
    downloadReleaseLink.hidden = true;
  }
}

function startUpdateCheck(force: boolean): void {
  const pending = checkForUpdate({ force });
  renderUpdateUi(getUpdateState());
  void pending.then((result) => {
    renderUpdateUi(result);
  });
}

async function openExternalUrl(url: string): Promise<void> {
  try {
    await invoke<void>('open_url', { url });
  } catch (error) {
    showToast('无法打开该链接', 'error');
    appendLog(`[错误] 打开链接失败：${errorMessage(error)}`);
  }
}

function openDownloadPage(): void {
  const latest = getUpdateState().latest;
  if (latest === null) {
    return;
  }
  void openExternalUrl(latest.htmlUrl);
}

// ---------- Event wiring ----------

function wireEvents(): void {
  exportEnabledInput.addEventListener('change', () => {
    if (currentSettings === null) {
      renderExportControls();
      return;
    }
    currentSettings.export_enabled = exportEnabledInput.checked;
    renderExportControls();
    persistSelection();
    appendLog(
      `[设置] 报告导出已${exportEnabledInput.checked ? '开启' : '关闭'}`,
    );
  });

  exportDirInput.addEventListener('input', () => {
    if (currentSettings === null) {
      return;
    }
    currentSettings.export_dir = exportDirInput.value;
  });

  exportDirInput.addEventListener('change', () => {
    if (currentSettings === null) {
      return;
    }
    currentSettings.export_dir = exportDirInput.value.trim();
    exportDirInput.value = currentSettings.export_dir;
    persistSelection();
  });

  maxTokensInput.addEventListener('input', () => {
    clearMaxTokensError();
  });

  exportDirBrowseBtn.addEventListener('click', () => {
    void (async () => {
      try {
        const selected = await openDialog({
          directory: true,
          multiple: false,
          title: '选择导出目录',
        });
        if (selected !== null && currentSettings !== null) {
          currentSettings.export_dir = selected;
          renderExportControls();
          persistSelection();
        }
      } catch (error) {
        appendLog(`[错误] 打开文件夹对话框失败：${errorMessage(error)}`);
      }
    })();
  });

  retentionOpenBtn.addEventListener('click', () => {
    void openRetentionFolder();
  });

  pathInput.addEventListener('input', () => {
    clearPathError();
    clearRunOutcome();
    updateActionButtons();
    schedulePathKindCheck();
  });

  browseFileBtn.addEventListener('click', () => {
    void (async () => {
      try {
        const selected = await openDialog({
          multiple: false,
          filters: [{ name: 'PDF 文件', extensions: ['pdf'] }],
        });
        if (selected !== null) {
          pathInput.value = selected;
          clearPathError();
          clearRunOutcome();
          updateActionButtons();
          schedulePathKindCheck();
        }
      } catch (error) {
        appendLog(`[错误] 打开文件对话框失败：${errorMessage(error)}`);
      }
    })();
  });

  browseFolderBtn.addEventListener('click', () => {
    void (async () => {
      try {
        const selected = await openDialog({
          directory: true,
          multiple: false,
        });
        if (selected !== null) {
          pathInput.value = selected;
          clearPathError();
          clearRunOutcome();
          updateActionButtons();
          schedulePathKindCheck();
        }
      } catch (error) {
        appendLog(`[错误] 打开文件夹对话框失败：${errorMessage(error)}`);
      }
    })();
  });

  reviewBtn.addEventListener('click', () => {
    void startRun('review');
  });
  extractBtn.addEventListener('click', () => {
    void startRun('extract');
  });
  cancelBtn.addEventListener('click', () => {
    void cancelRun();
  });

  tabReport.addEventListener('click', () => {
    activateTab('report');
  });
  tabLog.addEventListener('click', () => {
    activateTab('log');
  });

  const tablist = tabReport.parentElement;
  tablist?.addEventListener('keydown', (event) => {
    const key = event.key;
    if (
      key !== 'ArrowLeft' &&
      key !== 'ArrowRight' &&
      key !== 'Home' &&
      key !== 'End'
    ) {
      return;
    }
    event.preventDefault();
    const currentIsReport = tabReport.getAttribute('aria-selected') === 'true';
    let next: TabName;
    if (key === 'Home') {
      next = 'report';
    } else if (key === 'End') {
      next = 'log';
    } else if (key === 'ArrowLeft' || key === 'ArrowRight') {
      next = currentIsReport ? 'log' : 'report';
    } else {
      return;
    }
    activateTab(next, true);
  });

  copyReportBtn.addEventListener('click', () => {
    void (async () => {
      if (currentReportDir.length === 0) {
        return;
      }
      try {
        await navigator.clipboard.writeText(currentReportDir);
        showToast('已复制', 'success');
      } catch (error) {
        showToast(`复制失败：${errorMessage(error)}`, 'error');
      }
    })();
  });

  logPanel.addEventListener('scroll', () => {
    updateLogStick();
  });

  scrollBottomBtn.addEventListener('click', () => {
    logPanel.scrollTop = logPanel.scrollHeight;
    logStick = true;
    scrollBottomBtn.hidden = true;
    logPanel.focus();
  });

  guideBtn.addEventListener('click', () => {
    openGuide();
  });
  guideCloseBtn.addEventListener('click', () => {
    closeGuide();
  });
  guideCloseFooterBtn.addEventListener('click', () => {
    closeGuide();
  });
  guideModal.addEventListener('click', (event) => {
    if (event.target === guideModal) {
      closeGuide();
    }
  });
  guideModal.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      closeGuide();
      return;
    }
    if (guideCard !== null) {
      trapFocus(guideCard, event);
    }
  });
  guideTabs.forEach((tab, index) => {
    tab.addEventListener('click', () => {
      activateGuideTab(index);
    });
  });
  guideTablist?.addEventListener('keydown', (event) => {
    const key = event.key;
    if (
      key !== 'ArrowLeft' &&
      key !== 'ArrowRight' &&
      key !== 'Home' &&
      key !== 'End'
    ) {
      return;
    }
    event.preventDefault();
    if (key === 'Home') {
      activateGuideTab(0, true);
    } else if (key === 'End') {
      activateGuideTab(guideTabs.length - 1, true);
    } else if (key === 'ArrowLeft') {
      activateGuideTab(activeGuideTab - 1, true);
    } else {
      activateGuideTab(activeGuideTab + 1, true);
    }
  });

  updateLink.addEventListener('click', (event) => {
    event.preventDefault();
    void openSettings(ABOUT_TAB_INDEX);
  });
  checkUpdateBtn.addEventListener('click', () => {
    startUpdateCheck(true);
  });
  downloadReleaseLink.addEventListener('click', (event) => {
    event.preventDefault();
    openDownloadPage();
  });
  releaseNotesEl.addEventListener('click', (event) => {
    const anchor =
      event.target instanceof Element ? event.target.closest('a') : null;
    if (anchor === null) {
      return;
    }
    event.preventDefault();
    void openExternalUrl(anchor.getAttribute('href') ?? '');
  });

  settingsBtn.addEventListener('click', () => {
    void openSettings();
  });
  settingsCloseBtn.addEventListener('click', () => {
    closeSettings();
  });
  settingsCancelBtn.addEventListener('click', () => {
    closeSettings();
  });
  settingsSaveBtn.addEventListener('click', () => {
    void saveSettings();
  });
  settingsTabs.forEach((tab, index) => {
    tab.addEventListener('click', () => {
      activateSettingsTab(index);
    });
  });
  settingsTablist?.addEventListener('keydown', (event) => {
    const key = event.key;
    if (
      key !== 'ArrowUp' &&
      key !== 'ArrowDown' &&
      key !== 'Home' &&
      key !== 'End'
    ) {
      return;
    }
    event.preventDefault();
    if (key === 'Home') {
      activateSettingsTab(0, true);
    } else if (key === 'End') {
      activateSettingsTab(settingsTabs.length - 1, true);
    } else if (key === 'ArrowUp') {
      activateSettingsTab(activeSettingsTab - 1, true);
    } else {
      activateSettingsTab(activeSettingsTab + 1, true);
    }
  });

  settingsModal.addEventListener('click', (event) => {
    if (event.target === settingsModal) {
      closeSettings();
    }
  });

  settingsModal.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      closeSettings();
      return;
    }
    if (modalCard !== null) {
      trapFocus(modalCard, event);
    }
  });

  cacheDirBrowseBtn.addEventListener('click', () => {
    void browseCacheDir(cacheDirInput);
  });
  firstCacheDirBrowseBtn.addEventListener('click', () => {
    void browseCacheDir(firstCacheDirInput);
  });
  firstCacheDirInput.addEventListener('input', () => {
    hideCacheDirModalError();
    updateFirstCacheConfirmState();
  });
  firstCacheDirInput.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      if (!firstCacheDirConfirmBtn.disabled) {
        void persistCacheDirChoice(firstCacheDirInput.value.trim());
      }
    }
  });
  firstCacheDirConfirmBtn.addEventListener('click', () => {
    const value = firstCacheDirInput.value.trim();
    if (value.length === 0) {
      showCacheDirModalError(
        '请输入或选择缓存目录路径，或点击「使用默认缓存目录」',
      );
      return;
    }
    void persistCacheDirChoice(value);
  });
  firstCacheDirDefaultBtn.addEventListener('click', () => {
    void persistCacheDirChoice('');
  });
  cacheDirModal.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      // First-launch dialog requires an explicit choice; Escape is ignored.
      event.preventDefault();
      event.stopPropagation();
      return;
    }
    if (cacheDirModalCard !== null) {
      trapFocus(cacheDirModalCard, event);
    }
  });

  apiKeyToggle.addEventListener('click', () => {
    apiKeyInput.type = apiKeyInput.type === 'password' ? 'text' : 'password';
    updateApiKeyToggle();
  });
  mineruTokenToggle.addEventListener('click', () => {
    mineruTokenInput.type =
      mineruTokenInput.type === 'password' ? 'text' : 'password';
    updateApiKeyToggle();
  });
  paddleKeyToggle.addEventListener('click', () => {
    paddleKeyInput.type =
      paddleKeyInput.type === 'password' ? 'text' : 'password';
    updateApiKeyToggle();
  });
  ocrAdvancedToggle.addEventListener('click', () => {
    const expanded = ocrAdvancedToggle.getAttribute('aria-expanded') === 'true';
    setOcrAdvancedExpanded(!expanded);
  });

  certImportBtn.addEventListener('click', () => {
    void handleImportCertificate();
  });
  certUninstallBtn.addEventListener('click', () => {
    void handleUninstallCertificate();
  });

  settingsTutorialLink.addEventListener('click', () => {
    openTutorial();
  });
  tutorialCloseBtn.addEventListener('click', () => {
    closeTutorial();
  });
  tutorialCloseFooterBtn.addEventListener('click', () => {
    closeTutorial();
  });
  tutorialModal.addEventListener('click', (event) => {
    if (event.target === tutorialModal) {
      closeTutorial();
    }
  });
  tutorialModal.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      closeTutorial();
      return;
    }
    if (tutorialCard !== null) {
      trapFocus(tutorialCard, event);
    }
  });
  tutorialTabs.forEach((tab, index) => {
    tab.addEventListener('click', () => {
      activateTutorialTab(index);
    });
  });
  tutorialTablist?.addEventListener('keydown', (event) => {
    const key = event.key;
    if (
      key !== 'ArrowLeft' &&
      key !== 'ArrowRight' &&
      key !== 'Home' &&
      key !== 'End'
    ) {
      return;
    }
    event.preventDefault();
    if (key === 'Home') {
      activateTutorialTab(0, true);
    } else if (key === 'End') {
      activateTutorialTab(tutorialTabs.length - 1, true);
    } else if (key === 'ArrowLeft') {
      activateTutorialTab(activeTutorialTab - 1, true);
    } else {
      activateTutorialTab(activeTutorialTab + 1, true);
    }
  });

  addModelBtn.addEventListener('click', () => {
    openModelModal(null);
  });

  modelModal.addEventListener('click', (event) => {
    if (event.target === modelModal) {
      closeModelModal();
    }
  });
  modelModal.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      closeModelModal();
      return;
    }
    if (modelModalCard !== null) {
      trapFocus(modelModalCard, event);
    }
  });
  modelModalCloseBtn.addEventListener('click', () => {
    closeModelModal();
  });
  modelSaveBtn.addEventListener('click', () => {
    saveModelForm();
  });
  modelClearBtn.addEventListener('click', () => {
    clearModelForm();
  });
  modelNameInput.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      saveModelForm();
    }
  });
  advancedToggle.addEventListener('click', () => {
    const expanded = advancedToggle.getAttribute('aria-expanded') === 'true';
    setAdvancedExpanded(!expanded);
  });

  homeModelSelect.addEventListener('change', () => {
    if (currentSettings === null) {
      return;
    }
    const entry = currentSettings.models.find(
      (item) => item.name === homeModelSelect.value,
    );
    if (entry === undefined) {
      return;
    }
    currentSettings.selected_model = entry.name;
    currentSettings.selected_effort = '';
    currentSettings.selected_context_window = defaultContextFor(entry);
    renderHomeControls();
    updateGlobalStatus();
    persistSelection();
  });
  homeEffortSelect.addEventListener('change', () => {
    if (currentSettings === null) {
      return;
    }
    currentSettings.selected_effort = homeEffortSelect.value;
    persistSelection();
  });
  homeContextSelect.addEventListener('change', () => {
    if (currentSettings === null) {
      return;
    }
    currentSettings.selected_context_window = homeContextSelect.value;
    persistSelection();
  });
}

async function init(): Promise<void> {
  mountIcons();
  initTheme();
  settingsCloseBtn.innerHTML = icon('x', 16);
  modelModalCloseBtn.innerHTML = icon('x', 16);
  tutorialCloseBtn.innerHTML = icon('x', 16);
  guideCloseBtn.innerHTML = icon('x', 16);
  copyReportBtn.innerHTML = icon('copy', 16);
  updateApiKeyToggle();
  mountGuideShots();
  activateTutorialTab(0);
  activateGuideTab(0);
  activateSettingsTab(0);
  logEmpty.hidden = false;
  resetSteps('review');
  setRunning(false);
  wireEvents();
  await setupListeners();
  setStatusLine('');
  updateGlobalStatus();
  try {
    await refreshSettings();
  } catch (error) {
    const message = errorMessage(error);
    setStatusLine(`读取设置失败：${message}`);
    appendLog(`[错误] 读取设置失败：${message}`);
  }
  renderExportControls();
  void refreshPathKind();
  promptCacheDirIfNeeded();
  void refreshAboutVersion();
  renderUpdateUi(getUpdateState());
  startUpdateCheck(false);
}

void init().catch((error: unknown) => {
  setStatusLine(`初始化失败：${errorMessage(error)}`);
});
