import './style.css';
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
type StepName = 'extract' | 'llm' | 'report';
type StepState = 'pending' | 'active' | 'done' | 'error' | 'skip';
type RunKind = 'review' | 'extract';

// ---------- DOM references ----------

const homeModelSelect = byId<HTMLSelectElement>('home-model-select');
const homeEffortSelect = byId<HTMLSelectElement>('home-effort-select');
const homeContextSelect = byId<HTMLSelectElement>('home-context-select');
const homeModelHint = byId<HTMLParagraphElement>('home-model-hint');

const globalStatusDot = byId<HTMLSpanElement>('global-status-dot');
const globalStatusText = byId<HTMLSpanElement>('global-status-text');

const themeToggle = byId<HTMLButtonElement>('theme-toggle');
const aboutBtn = byId<HTMLButtonElement>('about-btn');
const settingsBtn = byId<HTMLButtonElement>('settings-btn');

const pathInput = byId<HTMLInputElement>('path-input');
const pathError = byId<HTMLParagraphElement>('path-error');
const browseFileBtn = byId<HTMLButtonElement>('browse-file-btn');
const browseFolderBtn = byId<HTMLButtonElement>('browse-folder-btn');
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
const reportEmpty = byId<HTMLDivElement>('report-empty');
const reportView = byId<HTMLDivElement>('report-view');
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
const modelsTbody = byId<HTMLTableSectionElement>('models-tbody');
const addModelBtn = byId<HTMLButtonElement>('add-model-btn');
const settingsError = byId<HTMLDivElement>('settings-error');
const settingsCancelBtn = byId<HTMLButtonElement>('settings-cancel-btn');
const settingsSaveBtn = byId<HTMLButtonElement>('settings-save-btn');
const saveSpinner = settingsSaveBtn.querySelector<HTMLSpanElement>('[data-spinner]');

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

const aboutModal = byId<HTMLDivElement>('about-modal');
const aboutCard = aboutModal.querySelector<HTMLDivElement>('.modal-card');
const aboutCloseBtn = byId<HTMLButtonElement>('about-close-btn');
const aboutCloseFooterBtn = byId<HTMLButtonElement>(
  'about-close-footer-btn',
);

// ---------- State ----------

let running = false;
let runKind: RunKind = 'review';
let runFinishedSeen = false;
let currentReportDir = '';

let currentSettings: Settings | null = null;
let settingsOpener: HTMLElement | null = null;
let certLocked = false;

let tutorialOpener: HTMLElement | null = null;
let activeTutorialTab = 0;

let aboutOpener: HTMLElement | null = null;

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

let logStick = true;

interface RunDetails {
  paper?: string;
  file?: string;
  backend?: string;
  cache?: string;
  pages?: number;
  model?: string;
  mode?: string;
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

// ---------- Progress band / steps / details ----------

function stepElement(name: StepName): HTMLLIElement {
  const element = stepsEl.querySelector<HTMLLIElement>(
    `[data-step="${name}"]`,
  );
  if (element === null) {
    throw new Error(`缺少步骤元素: ${name}`);
  }
  return element;
}

function setStep(name: StepName, state: StepState): void {
  const element = stepElement(name);
  element.dataset.state = state;
  const dot = element.querySelector<HTMLSpanElement>('.step__dot');
  if (dot === null) {
    return;
  }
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

function resetSteps(kind: RunKind): void {
  setStep('extract', 'pending');
  setStep('llm', kind === 'extract' ? 'skip' : 'pending');
  setStep('report', kind === 'extract' ? 'skip' : 'pending');
}

function markActiveStepError(): void {
  for (const name of ['extract', 'llm', 'report'] as StepName[]) {
    if (stepElement(name).dataset.state === 'active') {
      setStep(name, 'error');
      return;
    }
  }
}

function finalizeSteps(failed: number, cancelled: boolean): void {
  for (const name of ['extract', 'llm', 'report'] as StepName[]) {
    if (stepElement(name).dataset.state !== 'active') {
      continue;
    }
    if (cancelled) {
      setStep(name, 'skip');
    } else if (failed > 0) {
      setStep(name, 'error');
    } else {
      setStep(name, 'done');
    }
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
  reportEmpty.hidden = false;
  copyReportBtn.hidden = true;
  currentReportDir = '';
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
    panelReport.scrollTop = 0;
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
    reportView.hidden = false;
    currentReportDir = dir;
    copyReportBtn.hidden = false;
    activateTab('report');
    panelReport.scrollTop = 0;
  } catch (error) {
    appendLog(`[错误] 读取报告失败：${errorMessage(error)}`);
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
  resetSteps(kind);
  renderDetails();
  hideReport();
  setRunning(true);
  startElapsed();
  try {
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
      setStatusLine(`开始运行，共 ${count} 篇论文`);
      break;
    }
    case 'paper_started': {
      const paperId = String(payload.paper_id ?? '');
      if (runKind === 'review') {
        clearPerPaperDetails();
        resetSteps('review');
      }
      runDetails.paper = paperId;
      renderDetails();
      setStatusLine(`开始处理论文：${paperId}`);
      break;
    }
    case 'extract_started': {
      const file = String(payload.file ?? '');
      runDetails.file = file;
      renderDetails();
      setStep('extract', 'active');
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
      setStatusLine(
        `抽取完成：${file}（后端 ${backend}，${cacheText}，${pages} 页）`,
      );
      break;
    }
    case 'llm_started': {
      const model = String(payload.model ?? '');
      runDetails.model = model;
      renderDetails();
      setStep('llm', 'active');
      setStatusLine(`正在进行 LLM 审查：模型 ${model}`);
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
      setStep('llm', 'done');
      setStatusLine(
        `LLM 审查完成（模式 ${mode}，调用 ${calls} 次，` +
          `prompt ${promptTokens} / completion ${completionTokens} tokens）`,
      );
      break;
    }
    case 'report_written': {
      const paperId = String(payload.paper_id ?? '');
      const dir = String(payload.report_dir ?? '');
      setStep('report', 'done');
      setStatusLine(`报告已写入：${paperId}`);
      await showReport(dir, paperId);
      break;
    }
    case 'paper_finished': {
      const paperId = String(payload.paper_id ?? '');
      const status = String(payload.status ?? '');
      runDetails.paper = paperId;
      renderDetails();
      setStatusLine(`论文处理完成：${paperId}（${status}）`);
      break;
    }
    case 'paper_failed': {
      const paperId = String(payload.paper_id ?? '');
      const error = String(payload.error ?? '');
      markActiveStepError();
      runDetails.paper = paperId;
      renderDetails();
      lastRunError = `论文处理失败：${paperId}：${error}`;
      lastRunSucceeded = false;
      setStatusLine(`论文处理失败：${paperId}：${error}`);
      break;
    }
    case 'run_finished': {
      const ok = Number(payload.ok ?? 0);
      const failed = Number(payload.failed ?? 0);
      const cancelled = Boolean(payload.cancelled);
      runFinishedSeen = true;
      stopElapsed();
      finalizeSteps(failed, cancelled);
      const suffix = cancelled ? '（已取消）' : '';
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
  setStatusLine(`进程已退出：退出码 ${payload.code}${cancelledText}`);
  if (!runFinishedSeen) {
    finalizeSteps(payload.code === 0 ? 0 : 1, payload.cancelled);
  }
  if (payload.cancelled) {
    lastRunError = '';
    lastRunSucceeded = false;
  } else if (payload.code === 0) {
    lastRunError = '';
    lastRunSucceeded = true;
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
  renderHomeControls();
  updateGlobalStatus();
  updateActionButtons();
}

function buildSettingsFromModal(): Settings {
  const base = currentSettings;
  const locked = certLocked && base !== null;
  const baseOcr = base?.ocr;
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
    ocr,
    vision_enabled: visionEnabledInput.checked,
    vision_dpi: Number(visionDpiSelect.value),
    forensics_enabled: forensicsEnabledInput.checked,
    forensics_vision_base_url: forensicsVisionBaseUrlInput.value.trim(),
    forensics_vision_model: forensicsVisionModelInput.value.trim(),
    cert_installed: base?.cert_installed ?? false,
  };
}

async function openSettings(): Promise<void> {
  if (!settingsModal.hidden) {
    return;
  }
  hideSettingsError();
  try {
    const settings = await invoke<Settings>('get_settings');
    applySettingsToModal(settings);
    setOcrAdvancedExpanded(
      settings.ocr.paddleocr.url.length > 0 ||
        settings.ocr.paddleocr.model.length > 0,
    );
    modelModal.hidden = true;
    settingsOpener =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : settingsBtn;
    settingsModal.hidden = false;
    if (certLocked) {
      certUninstallBtn.focus();
    } else {
      baseUrlInput.focus();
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

// ---------- About modal ----------

function openAbout(): void {
  if (!aboutModal.hidden) {
    return;
  }
  aboutOpener =
    document.activeElement instanceof HTMLElement
      ? document.activeElement
      : aboutBtn;
  aboutModal.hidden = false;
  aboutCloseBtn.focus();
}

function closeAbout(): void {
  if (aboutModal.hidden) {
    return;
  }
  aboutModal.hidden = true;
  const opener = aboutOpener ?? aboutBtn;
  aboutOpener = null;
  opener.focus();
}

// ---------- Event wiring ----------

function wireEvents(): void {
  pathInput.addEventListener('input', () => {
    clearPathError();
    clearRunOutcome();
    updateActionButtons();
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

  aboutBtn.addEventListener('click', () => {
    openAbout();
  });
  aboutCloseBtn.addEventListener('click', () => {
    closeAbout();
  });
  aboutCloseFooterBtn.addEventListener('click', () => {
    closeAbout();
  });
  aboutModal.addEventListener('click', (event) => {
    if (event.target === aboutModal) {
      closeAbout();
    }
  });
  aboutModal.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      closeAbout();
      return;
    }
    if (aboutCard !== null) {
      trapFocus(aboutCard, event);
    }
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
  aboutCloseBtn.innerHTML = icon('x', 16);
  copyReportBtn.innerHTML = icon('copy', 16);
  updateApiKeyToggle();
  activateTutorialTab(0);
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
}

void init().catch((error: unknown) => {
  setStatusLine(`初始化失败：${errorMessage(error)}`);
});
