import './style.css';
import { invoke, listen, openDialog } from './bridge';
import { icon, type IconName } from './icons';
import { decorateReport, extractRisk, renderReport } from './markdown';
import {
  ALL_EFFORTS,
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
type RunBadge = 'idle' | 'running' | 'done' | 'failed' | 'cancelled';
type StepName = 'extract' | 'llm' | 'report';
type StepState = 'pending' | 'active' | 'done' | 'error' | 'skip';
type RunKind = 'review' | 'extract';

// ---------- DOM references ----------

const themeToggle = byId<HTMLButtonElement>('theme-toggle');
const settingsBtn = byId<HTMLButtonElement>('settings-btn');

const pathInput = byId<HTMLInputElement>('path-input');
const pathError = byId<HTMLParagraphElement>('path-error');
const browseFileBtn = byId<HTMLButtonElement>('browse-file-btn');
const browseFolderBtn = byId<HTMLButtonElement>('browse-folder-btn');
const reviewBtn = byId<HTMLButtonElement>('review-btn');
const extractBtn = byId<HTMLButtonElement>('extract-btn');
const cancelBtn = byId<HTMLButtonElement>('cancel-btn');

const statusBadge = byId<HTMLSpanElement>('status-badge');
const runProgress = byId<HTMLDivElement>('run-progress');
const stepsEl = byId<HTMLOListElement>('steps');
const detailsEl = byId<HTMLDListElement>('details');
const statusLine = byId<HTMLParagraphElement>('status-line');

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
const modelsList = byId<HTMLUListElement>('models-list');
const modelInput = byId<HTMLInputElement>('model-input');
const addModelBtn = byId<HTMLButtonElement>('add-model-btn');
const selectedModelSelect = byId<HTMLSelectElement>('selected-model-select');
const effortsGroup = byId<HTMLDivElement>('efforts-group');
const selectedEffortSelect = byId<HTMLSelectElement>('selected-effort-select');
const settingsError = byId<HTMLDivElement>('settings-error');
const settingsCancelBtn = byId<HTMLButtonElement>('settings-cancel-btn');
const settingsSaveBtn = byId<HTMLButtonElement>('settings-save-btn');
const saveSpinner = settingsSaveBtn.querySelector<HTMLSpanElement>('[data-spinner]');

// ---------- State ----------

let running = false;
let runKind: RunKind = 'review';
let runFinishedSeen = false;
let currentReportDir = '';

let modalModels: string[] = [];
let modalSelectedModel = '';
let modalSupportedEfforts = new Set<string>();
let settingsOpener: HTMLElement | null = null;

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
  const label = isDark ? '切换浅色模式' : '切换深色模式';
  themeToggle.innerHTML = icon(isDark ? 'sun' : 'moon', 18);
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

function setStatusLine(text: string): void {
  statusLine.textContent = text;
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

// ---------- Status badge / steps / details ----------

const BADGE_TEXT: Record<RunBadge, string> = {
  idle: '就绪',
  running: '运行中',
  done: '已完成',
  failed: '失败',
  cancelled: '已取消',
};

const BADGE_ICON: Partial<Record<RunBadge, IconName>> = {
  done: 'check',
  failed: 'alert',
  cancelled: 'ban',
};

function setBadge(kind: RunBadge): void {
  statusBadge.className = `status-badge status-badge--${kind}`;
  const lead = document.createElement('span');
  const badgeIcon = BADGE_ICON[kind];
  if (badgeIcon === undefined) {
    lead.className = 'status-badge__dot';
  } else {
    lead.className = 'status-badge__icon';
    lead.innerHTML = icon(badgeIcon, 12);
  }
  const text = document.createElement('span');
  text.className = 'status-badge__text';
  text.textContent = BADGE_TEXT[kind];
  statusBadge.replaceChildren(lead, text);
}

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

function setRunning(value: boolean): void {
  running = value;
  reviewBtn.disabled = value;
  extractBtn.disabled = value;
  cancelBtn.disabled = !value;
  runProgress.hidden = !value;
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
  runDetails = {};
  resetSteps(kind);
  renderDetails();
  setBadge('running');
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
    setBadge('failed');
    const message = errorMessage(error);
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
        setBadge('running');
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
      setBadge('failed');
      runDetails.paper = paperId;
      renderDetails();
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
      const state: RunBadge = cancelled
        ? 'cancelled'
        : failed > 0
          ? 'failed'
          : 'done';
      setBadge(state);
      const suffix = cancelled ? '（已取消）' : '';
      setStatusLine(`运行结束：成功 ${ok} 篇，失败 ${failed} 篇${suffix}`);
      setRunning(false);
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
    if (payload.cancelled) {
      setBadge('cancelled');
    } else if (payload.code === 0) {
      setBadge('done');
    } else {
      setBadge('failed');
    }
  }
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

function updateApiKeyToggle(): void {
  const visible = apiKeyInput.type === 'text';
  const label = visible ? '隐藏密钥' : '显示密钥';
  apiKeyToggle.innerHTML = icon(visible ? 'eyeOff' : 'eye', 16);
  apiKeyToggle.setAttribute('aria-label', label);
  apiKeyToggle.title = label;
}

function renderModels(): void {
  modelsList.replaceChildren();
  if (modalModels.length === 0) {
    const empty = document.createElement('li');
    empty.className = 'models-list__empty';
    empty.textContent = '尚未添加模型';
    modelsList.appendChild(empty);
    return;
  }
  for (const model of modalModels) {
    const item = document.createElement('li');
    item.className = 'models-list__item';
    const name = document.createElement('span');
    name.className = 'models-list__name';
    name.textContent = model;
    const removeBtn = document.createElement('button');
    removeBtn.type = 'button';
    removeBtn.className = 'icon-btn';
    removeBtn.setAttribute('aria-label', `删除模型 ${model}`);
    removeBtn.title = `删除模型 ${model}`;
    removeBtn.innerHTML = icon('x', 14);
    removeBtn.addEventListener('click', () => {
      modalModels = modalModels.filter((entry) => entry !== model);
      if (modalSelectedModel === model) {
        modalSelectedModel = modalModels.length > 0 ? modalModels[0] : '';
      }
      renderModels();
      renderModelSelect();
    });
    item.append(name, removeBtn);
    modelsList.appendChild(item);
  }
}

function renderModelSelect(): void {
  selectedModelSelect.replaceChildren();
  for (const model of modalModels) {
    const option = document.createElement('option');
    option.value = model;
    option.textContent = model;
    selectedModelSelect.appendChild(option);
  }
  if (
    modalSelectedModel.length > 0 &&
    modalModels.includes(modalSelectedModel)
  ) {
    selectedModelSelect.value = modalSelectedModel;
  } else {
    modalSelectedModel = modalModels.length > 0 ? modalModels[0] : '';
    selectedModelSelect.value = modalSelectedModel;
  }
}

function renderEfforts(): void {
  effortsGroup.replaceChildren();
  for (const effort of ALL_EFFORTS) {
    const chip = document.createElement('label');
    chip.className = 'chip-check';
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.className = 'chip-check__input';
    checkbox.value = effort;
    checkbox.checked = modalSupportedEfforts.has(effort);
    checkbox.addEventListener('change', () => {
      if (checkbox.checked) {
        modalSupportedEfforts.add(effort);
      } else {
        modalSupportedEfforts.delete(effort);
      }
      const current = selectedEffortSelect.value;
      const nextValue = modalSupportedEfforts.has(current) ? current : '';
      renderEffortSelect(nextValue);
    });
    const check = document.createElement('span');
    check.className = 'chip-check__check';
    check.innerHTML = icon('check', 10);
    const text = document.createElement('span');
    text.textContent = effort;
    chip.append(checkbox, check, text);
    effortsGroup.appendChild(chip);
  }
}

function renderEffortSelect(current: string): void {
  selectedEffortSelect.replaceChildren();
  const noneOption = document.createElement('option');
  noneOption.value = '';
  noneOption.textContent = '不设置';
  selectedEffortSelect.appendChild(noneOption);
  for (const effort of ALL_EFFORTS) {
    if (modalSupportedEfforts.has(effort)) {
      const option = document.createElement('option');
      option.value = effort;
      option.textContent = effort;
      selectedEffortSelect.appendChild(option);
    }
  }
  if (current.length > 0 && modalSupportedEfforts.has(current)) {
    selectedEffortSelect.value = current;
  } else {
    selectedEffortSelect.value = '';
  }
}

async function openSettings(): Promise<void> {
  if (!settingsModal.hidden) {
    return;
  }
  hideSettingsError();
  try {
    const settings = await invoke<Settings>('get_settings');
    baseUrlInput.value = settings.base_url;
    apiKeyInput.value = settings.api_key;
    apiKeyInput.type = 'password';
    updateApiKeyToggle();
    modalModels = [...settings.models];
    modalSelectedModel = settings.selected_model;
    modalSupportedEfforts = new Set(settings.supported_efforts);
    modelInput.value = '';
    renderModels();
    renderModelSelect();
    renderEfforts();
    renderEffortSelect(settings.selected_effort);
    settingsOpener =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : settingsBtn;
    settingsModal.hidden = false;
    baseUrlInput.focus();
  } catch (error) {
    const message = errorMessage(error);
    setStatusLine(`读取设置失败：${message}`);
    appendLog(`[错误] 读取设置失败：${message}`);
  }
}

function closeSettings(): void {
  apiKeyInput.value = '';
  apiKeyInput.type = 'password';
  updateApiKeyToggle();
  hideSettingsError();
  settingsModal.hidden = true;
  const opener = settingsOpener ?? settingsBtn;
  settingsOpener = null;
  opener.focus();
}

function addModel(): void {
  const value = modelInput.value.trim();
  if (value.length === 0) {
    return;
  }
  if (!modalModels.includes(value)) {
    modalModels.push(value);
    if (modalSelectedModel.length === 0) {
      modalSelectedModel = value;
    }
  }
  modelInput.value = '';
  renderModels();
  renderModelSelect();
}

async function saveSettings(): Promise<void> {
  hideSettingsError();
  if (modalModels.length === 0) {
    showSettingsError('支持的模型列表不能为空');
    return;
  }
  const settings: Settings = {
    base_url: baseUrlInput.value.trim(),
    api_key: apiKeyInput.value,
    models: [...modalModels],
    selected_model: selectedModelSelect.value,
    supported_efforts: ALL_EFFORTS.filter((effort) =>
      modalSupportedEfforts.has(effort),
    ),
    selected_effort: selectedEffortSelect.value,
  };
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

// ---------- Event wiring ----------

function wireEvents(): void {
  pathInput.addEventListener('input', () => {
    clearPathError();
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

  addModelBtn.addEventListener('click', () => {
    addModel();
  });
  modelInput.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      addModel();
    }
  });
  selectedModelSelect.addEventListener('change', () => {
    modalSelectedModel = selectedModelSelect.value;
  });
}

async function init(): Promise<void> {
  mountIcons();
  initTheme();
  settingsCloseBtn.innerHTML = icon('x', 16);
  copyReportBtn.innerHTML = icon('copy', 16);
  logEmpty.hidden = false;
  setBadge('idle');
  resetSteps('review');
  setRunning(false);
  wireEvents();
  await setupListeners();
  setStatusLine('就绪');
}

void init().catch((error: unknown) => {
  setStatusLine(`初始化失败：${errorMessage(error)}`);
});
