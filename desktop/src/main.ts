import { invoke } from '@tauri-apps/api/core';
import { listen } from '@tauri-apps/api/event';
import { open } from '@tauri-apps/plugin-dialog';
import {
  ALL_EFFORTS,
  type RunEventPayload,
  type RunExitPayload,
  type Settings,
} from './types';

function byId<T extends HTMLElement>(id: string): T {
  const element = document.getElementById(id);
  if (element === null) {
    throw new Error(`缺少界面元素: ${id}`);
  }
  return element as T;
}

const pathInput = byId<HTMLInputElement>('path-input');
const browseFileBtn = byId<HTMLButtonElement>('browse-file-btn');
const browseFolderBtn = byId<HTMLButtonElement>('browse-folder-btn');
const extractBtn = byId<HTMLButtonElement>('extract-btn');
const reviewBtn = byId<HTMLButtonElement>('review-btn');
const cancelBtn = byId<HTMLButtonElement>('cancel-btn');
const statusLine = byId<HTMLDivElement>('status-line');
const logPanel = byId<HTMLPreElement>('log-panel');
const reportSection = byId<HTMLElement>('report-section');
const reportDir = byId<HTMLDivElement>('report-dir');
const reportContent = byId<HTMLPreElement>('report-content');
const settingsBtn = byId<HTMLButtonElement>('settings-btn');

const settingsModal = byId<HTMLDivElement>('settings-modal');
const baseUrlInput = byId<HTMLInputElement>('base-url-input');
const apiKeyInput = byId<HTMLInputElement>('api-key-input');
const modelsList = byId<HTMLUListElement>('models-list');
const modelInput = byId<HTMLInputElement>('model-input');
const addModelBtn = byId<HTMLButtonElement>('add-model-btn');
const selectedModelSelect = byId<HTMLSelectElement>('selected-model-select');
const effortsGroup = byId<HTMLDivElement>('efforts-group');
const selectedEffortSelect = byId<HTMLSelectElement>(
  'selected-effort-select',
);
const settingsError = byId<HTMLDivElement>('settings-error');
const settingsCancelBtn = byId<HTMLButtonElement>('settings-cancel-btn');
const settingsSaveBtn = byId<HTMLButtonElement>('settings-save-btn');

let running = false;
let modalModels: string[] = [];
let modalSelectedModel = '';
let modalSupportedEfforts = new Set<string>();

function setStatus(text: string): void {
  statusLine.textContent = text;
}

function appendLog(text: string): void {
  const line = text.endsWith('\n') ? text : `${text}\n`;
  logPanel.textContent += line;
  logPanel.scrollTop = logPanel.scrollHeight;
}

function setRunning(value: boolean): void {
  running = value;
  extractBtn.disabled = value;
  reviewBtn.disabled = value;
  cancelBtn.disabled = !value;
}

function errorMessage(error: unknown): string {
  if (error instanceof Error) {
    return error.message;
  }
  return String(error);
}

async function showReport(dir: string): Promise<void> {
  try {
    const markdown = await invoke<string>('read_report_markdown', {
      reportDir: dir,
    });
    reportDir.textContent = `报告目录：${dir}`;
    reportContent.textContent = markdown;
    reportSection.classList.remove('hidden');
  } catch (error) {
    appendLog(`[错误] 读取报告失败：${errorMessage(error)}`);
  }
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

async function handleRunEvent(payload: RunEventPayload): Promise<void> {
  const detail = formatEventDetail(payload);
  appendLog(`[事件] ${payload.event} ${detail}`.trimEnd());
  switch (payload.event) {
    case 'run_started': {
      const count = Number(payload.count ?? 0);
      setStatus(`开始运行，共 ${count} 篇论文`);
      break;
    }
    case 'paper_started': {
      const paperId = String(payload.paper_id ?? '');
      setStatus(`开始处理论文：${paperId}`);
      break;
    }
    case 'extract_started': {
      const file = String(payload.file ?? '');
      setStatus(`正在抽取文本：${file}`);
      break;
    }
    case 'extract_finished': {
      const file = String(payload.file ?? '');
      const backend = String(payload.backend ?? '');
      const cacheHit = Boolean(payload.cache_hit);
      const pages = Number(payload.pages ?? 0);
      const cacheText = cacheHit ? '缓存命中' : '缓存未命中';
      setStatus(
        `抽取完成：${file}（后端 ${backend}，${cacheText}，${pages} 页）`,
      );
      break;
    }
    case 'llm_started': {
      const model = String(payload.model ?? '');
      setStatus(`正在进行 LLM 审查：模型 ${model}`);
      break;
    }
    case 'llm_finished': {
      const mode = String(payload.mode ?? '');
      const calls = Number(payload.calls ?? 0);
      const promptTokens = Number(payload.prompt_tokens ?? 0);
      const completionTokens = Number(payload.completion_tokens ?? 0);
      setStatus(
        `LLM 审查完成（模式 ${mode}，调用 ${calls} 次，` +
          `prompt ${promptTokens} / completion ${completionTokens} tokens）`,
      );
      break;
    }
    case 'report_written': {
      const paperId = String(payload.paper_id ?? '');
      const dir = String(payload.report_dir ?? '');
      setStatus(`报告已写入：${paperId}`);
      await showReport(dir);
      break;
    }
    case 'paper_finished': {
      const paperId = String(payload.paper_id ?? '');
      const status = String(payload.status ?? '');
      setStatus(`论文处理完成：${paperId}（${status}）`);
      break;
    }
    case 'paper_failed': {
      const paperId = String(payload.paper_id ?? '');
      const error = String(payload.error ?? '');
      setStatus(`论文处理失败：${paperId}：${error}`);
      break;
    }
    case 'run_finished': {
      const ok = Number(payload.ok ?? 0);
      const failed = Number(payload.failed ?? 0);
      const cancelled = Boolean(payload.cancelled);
      const suffix = cancelled ? '（已取消）' : '';
      setStatus(`运行结束：成功 ${ok} 篇，失败 ${failed} 篇${suffix}`);
      setRunning(false);
      break;
    }
    default:
      break;
  }
}

function handleRunExit(payload: RunExitPayload): void {
  setRunning(false);
  appendLog(
    `[退出] 类型=${payload.kind} 退出码=${payload.code} 已取消=${String(
      payload.cancelled,
    )}`,
  );
  const cancelledText = payload.cancelled ? '（已取消）' : '';
  setStatus(`进程已退出：退出码 ${payload.code}${cancelledText}`);
}

async function startRun(kind: 'extract' | 'review'): Promise<void> {
  if (running) {
    return;
  }
  const rawPath = pathInput.value.trim();
  if (rawPath.length === 0) {
    setStatus('请先输入或选择论文路径');
    appendLog('[提示] 路径不能为空');
    return;
  }
  if (kind === 'extract' && !rawPath.toLowerCase().endsWith('.pdf')) {
    setStatus('解析仅支持单个 PDF 文件，请检查路径后缀');
    appendLog('[提示] 解析要求路径为 .pdf 文件');
    return;
  }
  setRunning(true);
  reportSection.classList.add('hidden');
  try {
    if (kind === 'extract') {
      await invoke<void>('start_extract', { path: rawPath });
      setStatus('正在解析文本...');
    } else {
      await invoke<void>('start_review', { path: rawPath });
      setStatus('正在审查论文...');
    }
    appendLog(
      `[启动] ${kind === 'extract' ? '解析' : '审查'}：${rawPath}`,
    );
  } catch (error) {
    setRunning(false);
    const message = errorMessage(error);
    setStatus(`启动失败：${message}`);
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
    setStatus('正在取消...');
  } catch (error) {
    const message = errorMessage(error);
    setStatus(`取消失败：${message}`);
    appendLog(`[错误] 取消失败：${message}`);
  }
}

function renderModels(): void {
  modelsList.textContent = '';
  for (const model of modalModels) {
    const item = document.createElement('li');
    const name = document.createElement('span');
    name.textContent = model;
    const removeBtn = document.createElement('button');
    removeBtn.type = 'button';
    removeBtn.textContent = '删除';
    removeBtn.addEventListener('click', () => {
      modalModels = modalModels.filter((entry) => entry !== model);
      if (modalSelectedModel === model) {
        modalSelectedModel = modalModels.length > 0 ? modalModels[0] : '';
      }
      renderModels();
      renderModelSelect();
    });
    item.appendChild(name);
    item.appendChild(removeBtn);
    modelsList.appendChild(item);
  }
}

function renderModelSelect(): void {
  selectedModelSelect.textContent = '';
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
  effortsGroup.textContent = '';
  for (const effort of ALL_EFFORTS) {
    const label = document.createElement('label');
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.value = effort;
    checkbox.checked = modalSupportedEfforts.has(effort);
    checkbox.addEventListener('change', () => {
      if (checkbox.checked) {
        modalSupportedEfforts.add(effort);
      } else {
        modalSupportedEfforts.delete(effort);
      }
      if (
        selectedEffortSelect.value.length > 0 &&
        !modalSupportedEfforts.has(selectedEffortSelect.value)
      ) {
        selectedEffortSelect.value = '';
      }
      renderEffortSelect(selectedEffortSelect.value);
    });
    label.appendChild(checkbox);
    label.appendChild(document.createTextNode(effort));
    effortsGroup.appendChild(label);
  }
}

function renderEffortSelect(current: string): void {
  selectedEffortSelect.textContent = '';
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
  settingsError.textContent = '';
  try {
    const settings = await invoke<Settings>('get_settings');
    baseUrlInput.value = settings.base_url;
    apiKeyInput.value = settings.api_key;
    modalModels = [...settings.models];
    modalSelectedModel = settings.selected_model;
    modalSupportedEfforts = new Set(settings.supported_efforts);
    renderModels();
    renderModelSelect();
    renderEfforts();
    renderEffortSelect(settings.selected_effort);
    settingsModal.classList.remove('hidden');
  } catch (error) {
    const message = errorMessage(error);
    setStatus(`读取设置失败：${message}`);
    appendLog(`[错误] 读取设置失败：${message}`);
  }
}

function closeSettings(): void {
  apiKeyInput.value = '';
  settingsModal.classList.add('hidden');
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
  settingsError.textContent = '';
  if (modalModels.length === 0) {
    settingsError.textContent = '支持的模型列表不能为空';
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
  try {
    await invoke<void>('save_settings', { settings });
    closeSettings();
    setStatus('设置已保存');
    appendLog('[设置] 已保存');
  } catch (error) {
    settingsError.textContent = errorMessage(error);
  } finally {
    settingsSaveBtn.disabled = false;
  }
}

async function setupListeners(): Promise<void> {
  await listen<RunEventPayload>('run-event', (event) => {
    void handleRunEvent(event.payload);
  });
  await listen<string>('run-log', (event) => {
    appendLog(event.payload);
  });
  await listen<RunExitPayload>('run-exit', (event) => {
    handleRunExit(event.payload);
  });
}

async function init(): Promise<void> {
  browseFileBtn.addEventListener('click', () => {
    void (async () => {
      const selected = await open({
        multiple: false,
        filters: [{ name: 'PDF 文件', extensions: ['pdf'] }],
      });
      if (typeof selected === 'string' && selected.length > 0) {
        pathInput.value = selected;
      }
    })();
  });
  browseFolderBtn.addEventListener('click', () => {
    void (async () => {
      const selected = await open({ directory: true, multiple: false });
      if (typeof selected === 'string' && selected.length > 0) {
        pathInput.value = selected;
      }
    })();
  });
  extractBtn.addEventListener('click', () => {
    void startRun('extract');
  });
  reviewBtn.addEventListener('click', () => {
    void startRun('review');
  });
  cancelBtn.addEventListener('click', () => {
    void cancelRun();
  });
  settingsBtn.addEventListener('click', () => {
    void openSettings();
  });
  settingsCancelBtn.addEventListener('click', () => {
    closeSettings();
  });
  settingsSaveBtn.addEventListener('click', () => {
    void saveSettings();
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
  settingsModal.addEventListener('click', (event) => {
    if (event.target === settingsModal) {
      closeSettings();
    }
  });
  setRunning(running);
  await setupListeners();
  setStatus('就绪');
}

void init().catch((error: unknown) => {
  setStatus(`初始化失败：${errorMessage(error)}`);
});
