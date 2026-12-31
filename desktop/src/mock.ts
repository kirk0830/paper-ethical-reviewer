/**
 * Dev-only mock backend for browser preview (no Tauri runtime).
 *
 * Loaded exclusively via dynamic import from bridge.ts when running under
 * Vite dev server without `__TAURI_INTERNALS__`. Never bundled in production.
 */

import type { OpenDialogOptions } from '@tauri-apps/plugin-dialog';
import {
  ALL_EFFORTS,
  CONTEXT_WINDOWS,
  DEFAULT_CONTEXT_WINDOW,
  DEFAULT_VISION_DPI,
  OCR_MODES,
  PROVIDERS,
  VISION_DPIS,
  type ModelEntry,
  type OcrConfig,
  type Settings,
} from './types';

const MOCK_PAPER_ID = 'demo-paper-0001';
const MOCK_REPORT_DIR = 'D:\\Downloads\\reports\\demo-paper-0001';
const MOCK_PARTIAL_REPORT_DIR =
  'D:\\Downloads\\reports\\demo-paper-0001-partial';
const MOCK_FILE = 'sample-paper.pdf';
const MOCK_CERT_FILE = 'D:\\Downloads\\paper-review-config.cert';
const MOCK_CACHE_DIR = 'D:\\paper-review-cache';
const MOCK_REPORTS_DIR =
  'C:\\Users\\demo\\AppData\\Roaming\\paper-ethical-reviewer\\reports';
const MOCK_EXPORT_DIR = 'D:\\Downloads\\exports';

const URL_PARAMS = new URLSearchParams(window.location.search);
const MOCK_PARTIAL = URL_PARAMS.get('mockPartial') === '1';
const MOCK_FIRST_CACHE = URL_PARAMS.get('firstCache') === '1';
const MOCK_BATCH = URL_PARAMS.get('mockBatch') === '1';
const MOCK_EXPORT_MODE = URL_PARAMS.get('mockExport') ?? '';

const MOCK_APP_VERSION = '0.1.2';
const MOCK_REPO_URL = 'https://github.com/kirk0830/paper-ethical-reviewer';
const ALLOWED_URL_PREFIX = 'https://github.com/kirk0830/paper-ethical-reviewer/';

export type MockUpdateMode = 'available' | 'uptodate' | 'error';
const MOCK_UPDATE_MODES: ReadonlyArray<MockUpdateMode> = [
  'available',
  'uptodate',
  'error',
];

function parseUpdateMode(value: string | null): MockUpdateMode {
  return MOCK_UPDATE_MODES.includes(value as MockUpdateMode)
    ? (value as MockUpdateMode)
    : 'uptodate';
}

let mockUpdateMode: MockUpdateMode = parseUpdateMode(
  URL_PARAMS.get('mockUpdate'),
);

const MOCK_RELEASE_NOTE_AVAILABLE = `## 更新内容

### 新增
- 应用内检查更新：启动后自动感知新版本，顶栏提示「有新版本可用」
- 设置新增「关于」选项卡，版本信息自动读取

### 改进
- 若干界面细节优化

[查看完整变更说明](${MOCK_REPO_URL}/compare/v0.1.2...v0.1.3)
[查看更新日志](CHANGELOG.md)`;

const MOCK_RELEASE_NOTE_UPTODATE = `## 更新内容

- 当前已是最新版本。

[查看本次发布](${MOCK_REPO_URL}/releases/tag/v0.1.2)`;

declare global {
  interface Window {
    __perMockUpdate?: { setMode: (mode: MockUpdateMode) => void };
  }
}

window.__perMockUpdate = {
  setMode: (mode: MockUpdateMode) => {
    if (!MOCK_UPDATE_MODES.includes(mode)) {
      return;
    }
    mockUpdateMode = mode;
    log(`[模拟] 更新检查模式切换为：${mode}`);
  },
};

/**
 * Returns the mock latest-release payload for dev preview.
 *
 * Returns:
 *   Deterministic release payload or a rejection in "error" mode.
 */
export async function mockFetchLatestRelease(): Promise<{
  tagName: string;
  body: string;
  htmlUrl: string;
}> {
  await delay(300);
  if (mockUpdateMode === 'error') {
    throw new Error('更新检查失败（模拟）');
  }
  if (mockUpdateMode === 'available') {
    return {
      tagName: 'v0.1.3',
      body: MOCK_RELEASE_NOTE_AVAILABLE,
      htmlUrl: `${MOCK_REPO_URL}/releases/tag/v0.1.3`,
    };
  }
  return {
    tagName: 'v0.1.2',
    body: MOCK_RELEASE_NOTE_UPTODATE,
    htmlUrl: `${MOCK_REPO_URL}/releases/tag/v0.1.2`,
  };
}

function defaultOcr(): OcrConfig {
  return {
    mode: 'auto',
    cloud_provider: 'mineru',
    fallback_provider: 'paddleocr',
    mineru: { token: '' },
    paddleocr: { api_key: '', url: '', model: '' },
  };
}

function certSettings(): Settings {
  return {
    base_url: 'https://api.deepseek.com/v1',
    api_key: 'sk-demo-certificate-key',
    models: [
      {
        name: 'DeepSeek-V4.1-Flash-1214',
        efforts: [...ALL_EFFORTS],
        context_windows: [...CONTEXT_WINDOWS],
      },
    ],
    selected_model: 'DeepSeek-V4.1-Flash-1214',
    selected_effort: '',
    selected_context_window: DEFAULT_CONTEXT_WINDOW,
    max_tokens: '',
    ocr: {
      mode: 'auto',
      cloud_provider: 'mineru',
      fallback_provider: 'paddleocr',
      mineru: { token: 'demo-mineru-token' },
      paddleocr: {
        api_key: 'demo-paddleocr-key',
        url: 'https://demo.paddleocr.local',
        model: 'PaddleOCR-VL',
      },
    },
    vision_enabled: true,
    vision_dpi: DEFAULT_VISION_DPI,
    forensics_enabled: false,
    forensics_vision_base_url: '',
    forensics_vision_model: '',
    cert_installed: true,
    cache_dir: '',
    cache_dir_prompted: true,
    export_enabled: false,
    export_dir: '',
  };
}

type Listener = (payload: unknown) => void;

const listeners = new Map<string, Set<Listener>>();
const timers = new Set<ReturnType<typeof setTimeout>>();
let running = false;
let cancelled = false;

let settings: Settings = {
  base_url: '',
  api_key: '',
  models: [],
  selected_model: '',
  selected_effort: '',
  selected_context_window: '',
  max_tokens: '',
  ocr: defaultOcr(),
  vision_enabled: true,
  vision_dpi: DEFAULT_VISION_DPI,
  forensics_enabled: false,
  forensics_vision_base_url: '',
  forensics_vision_model: '',
  cert_installed: false,
  cache_dir: '',
  // Default preview skips the first-launch dialog; `?firstCache=1` shows it.
  cache_dir_prompted: !MOCK_FIRST_CACHE,
  export_enabled: false,
  export_dir: '',
};

let mockInputPath = '';

function cloneSettings(value: Settings): Settings {
  return {
    base_url: value.base_url,
    api_key: value.api_key,
    models: value.models.map((entry) => ({
      name: entry.name,
      efforts: [...entry.efforts],
      context_windows: [...entry.context_windows],
    })),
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

function validateOcr(input: OcrConfig | undefined): OcrConfig {
  const raw = input ?? defaultOcr();
  const mode = OCR_MODES.includes(raw.mode) ? raw.mode : 'auto';
  const cloud = PROVIDERS.includes(raw.cloud_provider)
    ? raw.cloud_provider
    : 'mineru';
  const fallbackRaw = raw.fallback_provider;
  const fallback =
    fallbackRaw === '' || PROVIDERS.includes(fallbackRaw)
      ? fallbackRaw
      : 'paddleocr';
  return {
    mode,
    cloud_provider: cloud,
    fallback_provider: fallback,
    mineru: { token: raw.mineru?.token ?? '' },
    paddleocr: {
      api_key: raw.paddleocr?.api_key ?? '',
      url: (raw.paddleocr?.url ?? '').trim(),
      model: (raw.paddleocr?.model ?? '').trim(),
    },
  };
}

function normalizeEfforts(raw: string[]): string[] {
  return ALL_EFFORTS.filter((valid) => raw.some((v) => v.trim() === valid));
}

function normalizeContextWindows(raw: string[]): string[] {
  const windows = CONTEXT_WINDOWS.filter((valid) =>
    raw.some((v) => v.trim() === valid),
  );
  return windows.length === 0 ? [DEFAULT_CONTEXT_WINDOW] : windows;
}

function validateSettings(input: Settings): Settings {
  const baseUrl = input.base_url.trim();
  const apiKey = input.api_key;
  const models: ModelEntry[] = [];
  for (const entry of input.models) {
    const name = entry.name.trim();
    if (
      name.length === 0 ||
      models.some((existing) => existing.name === name)
    ) {
      continue;
    }
    models.push({
      name,
      efforts: normalizeEfforts(entry.efforts ?? []),
      context_windows: normalizeContextWindows(entry.context_windows ?? []),
    });
  }
  const ocr = validateOcr(input.ocr);
  const visionEnabled =
    typeof input.vision_enabled === 'boolean' ? input.vision_enabled : true;
  const visionDpi = VISION_DPIS.includes(input.vision_dpi)
    ? input.vision_dpi
    : DEFAULT_VISION_DPI;
  const certInstalled = Boolean(input.cert_installed);
  const forensicsEnabled =
    typeof input.forensics_enabled === 'boolean'
      ? input.forensics_enabled
      : false;
  const forensicsVisionBaseUrl = (input.forensics_vision_base_url ?? '').trim();
  const forensicsVisionModel = (input.forensics_vision_model ?? '').trim();
  const cacheDir = (input.cache_dir ?? '').trim();
  const cacheDirPrompted =
    Boolean(input.cache_dir_prompted) || cacheDir.length > 0;
  const exportEnabled = Boolean(input.export_enabled);
  const exportDir = (input.export_dir ?? '').trim();
  const rawMaxTokens = (input.max_tokens ?? '').trim();
  if (
    rawMaxTokens.length > 0 &&
    !(
      /^\d+$/.test(rawMaxTokens) &&
      Number.isSafeInteger(Number(rawMaxTokens)) &&
      Number(rawMaxTokens) > 0
    )
  ) {
    throw new Error('max_tokens 必须为空或正整数');
  }
  const maxTokens =
    rawMaxTokens.length === 0 ? '' : String(Number(rawMaxTokens));
  if (models.length === 0) {
    return {
      base_url: baseUrl,
      api_key: apiKey,
      models,
      selected_model: '',
      selected_effort: '',
      selected_context_window: '',
      max_tokens: maxTokens,
      ocr,
      vision_enabled: visionEnabled,
      vision_dpi: visionDpi,
      forensics_enabled: forensicsEnabled,
      forensics_vision_base_url: forensicsVisionBaseUrl,
      forensics_vision_model: forensicsVisionModel,
      cert_installed: certInstalled,
      cache_dir: cacheDir,
      cache_dir_prompted: cacheDirPrompted,
      export_enabled: exportEnabled,
      export_dir: exportDir,
    };
  }
  const requested = input.selected_model.trim();
  const model = models.find((entry) => entry.name === requested) ?? models[0];
  const requestedEffort = input.selected_effort.trim();
  const selectedEffort =
    requestedEffort.length > 0 && model.efforts.includes(requestedEffort)
      ? requestedEffort
      : '';
  const requestedWindow = input.selected_context_window.trim();
  let selectedWindow: string;
  if (model.context_windows.includes(requestedWindow)) {
    selectedWindow = requestedWindow;
  } else if (model.context_windows.includes(DEFAULT_CONTEXT_WINDOW)) {
    selectedWindow = DEFAULT_CONTEXT_WINDOW;
  } else {
    selectedWindow = model.context_windows[0];
  }
  return {
    base_url: baseUrl,
    api_key: apiKey,
    models,
    selected_model: model.name,
    selected_effort: selectedEffort,
    selected_context_window: selectedWindow,
    max_tokens: maxTokens,
    ocr,
    vision_enabled: visionEnabled,
    vision_dpi: visionDpi,
    forensics_enabled: forensicsEnabled,
    forensics_vision_base_url: forensicsVisionBaseUrl,
    forensics_vision_model: forensicsVisionModel,
    cert_installed: certInstalled,
    cache_dir: cacheDir,
    cache_dir_prompted: cacheDirPrompted,
    export_enabled: exportEnabled,
    export_dir: exportDir,
  };
}

function emit(event: string, payload: unknown): void {
  const handlers = listeners.get(event);
  if (handlers === undefined) {
    return;
  }
  for (const handler of handlers) {
    handler(payload);
  }
}

function clearTimers(): void {
  for (const timer of timers) {
    clearTimeout(timer);
  }
  timers.clear();
}

function later(delayMs: number, fn: () => void): void {
  const timer = setTimeout(() => {
    timers.delete(timer);
    if (!cancelled) {
      fn();
    }
  }, delayMs);
  timers.add(timer);
}

function log(message: string): void {
  emit('run-log', message);
}

function runReviewSequence(): void {
  const model = settings.selected_model;
  const total = 3;
  const pageSets: number[][] = [
    [1, 2, 3, 4],
    [5, 6, 7, 8],
    [9, 10, 11, 12],
  ];
  const steps: Array<[number, () => void]> = [];
  const push = (delay: number, action: () => void): void => {
    steps.push([delay, action]);
  };

  push(0, () => {
    log('启动 CLI：类型=review PID=4242 程序=paper-review.exe（浏览器模拟）');
    emit('run-event', { event: 'run_started', count: 1 });
  });
  push(350, () => {
    log('discover: 1 篇论文待处理');
    emit('run-event', { event: 'paper_started', paper_id: MOCK_PAPER_ID });
  });
  push(300, () => {
    log('extract: 开始抽取文本 ' + MOCK_FILE);
    emit('run-event', {
      event: 'extract_started',
      paper_id: MOCK_PAPER_ID,
      file: MOCK_FILE,
    });
  });
  push(700, () => {
    log('extract: 完成（local_pypdfium2，12 页）');
    emit('run-event', {
      event: 'extract_finished',
      paper_id: MOCK_PAPER_ID,
      file: MOCK_FILE,
      backend: 'local_pypdfium2',
      cache_hit: false,
      pages: 12,
    });
  });
  push(300, () => {
    log('llm: 准备审查，模型 ' + model);
    emit('run-event', { event: 'llm_started', model });
  });
  push(200, () => {
    log(`llm: 切分为 ${total} 批（map-reduce）`);
    emit('run-event', { event: 'llm_plan', mode: 'map-reduce', batches: total });
  });

  // Batch 1: cached in partial mode, normal otherwise.
  push(200, () => {
    log('llm: 第 1/3 批开始（' + MOCK_FILE + ' 第 1–4 页）');
    emit('run-event', {
      event: 'batch_started',
      index: 1,
      total,
      document: MOCK_FILE,
      pages: pageSets[0],
      cached_hint: MOCK_PARTIAL,
    });
  });
  push(800, () => {
    if (MOCK_PARTIAL) {
      log('llm: 第 1/3 批命中批次缓存，未重复消耗 tokens');
    }
    emit('run-event', {
      event: 'batch_finished',
      index: 1,
      total,
      status: MOCK_PARTIAL ? 'cached' : 'ok',
      pages: pageSets[0],
      issues: 1,
    });
  });

  // Batch 2: split progress; fails in partial mode, succeeds otherwise.
  push(150, () => {
    log('llm: 第 2/3 批开始（' + MOCK_FILE + ' 第 5–8 页）');
    emit('run-event', {
      event: 'batch_started',
      index: 2,
      total,
      document: MOCK_FILE,
      pages: pageSets[1],
      cached_hint: false,
    });
  });
  push(450, () => {
    log('llm: 第 2/3 批正在二分降批：子批 1/2');
    emit('run-event', {
      event: 'batch_progress',
      index: 2,
      total,
      phase: 'split',
      detail: '第 2/3 批正在二分降批：子批 1/2',
      sub_index: 1,
      sub_total: 2,
    });
  });
  push(600, () => {
    log('llm: 第 2/3 批正在审查子批 2/2');
    emit('run-event', {
      event: 'batch_progress',
      index: 2,
      total,
      phase: 'sub_batch',
      detail: '第 2/3 批正在审查子批 2/2',
      sub_index: 2,
      sub_total: 2,
    });
  });
  if (MOCK_PARTIAL) {
    push(500, () => {
      log('llm: 第 2/3 批进入容错抢救：保留 0 条完整问题、丢弃 3 条残缺条目');
      emit('run-event', {
        event: 'batch_progress',
        index: 2,
        total,
        phase: 'salvage',
        detail: '第 2/3 批进入容错抢救：保留 0 条完整问题、丢弃 3 条残缺条目',
      });
    });
  }
  push(600, () => {
    if (MOCK_PARTIAL) {
      log('llm: 第 2/3 批审查失败，继续后续批次');
      emit('run-event', {
        event: 'batch_finished',
        index: 2,
        total,
        status: 'failed',
        pages: pageSets[1],
        issues: 0,
      });
      return;
    }
    emit('run-event', {
      event: 'batch_finished',
      index: 2,
      total,
      status: 'ok',
      pages: pageSets[1],
      issues: 1,
    });
  });

  // Batch 3.
  push(150, () => {
    log('llm: 第 3/3 批开始（' + MOCK_FILE + ' 第 9–12 页）');
    emit('run-event', {
      event: 'batch_started',
      index: 3,
      total,
      document: MOCK_FILE,
      pages: pageSets[2],
      cached_hint: false,
    });
  });
  push(700, () => {
    emit('run-event', {
      event: 'batch_finished',
      index: 3,
      total,
      status: 'ok',
      pages: pageSets[2],
      issues: 1,
    });
  });

  push(250, () => {
    if (MOCK_PARTIAL) {
      log('llm: 合并批次结果（成功 2/3 批，失败 1 批）');
      emit('run-event', {
        event: 'merge_started',
        total,
        succeeded: 2,
        failed: 1,
      });
      return;
    }
    log('llm: 合并批次结果（成功 3/3 批）');
    emit('run-event', { event: 'merge_started', total, succeeded: 3, failed: 0 });
  });
  push(600, () => {
    emit('run-event', { event: 'merge_finished', fallback: false });
  });
  push(200, () => {
    if (MOCK_PARTIAL) {
      log('llm: 完成（map-reduce，3 次调用，28120/2380 tokens）');
      emit('run-event', {
        event: 'llm_finished',
        mode: 'map-reduce',
        calls: 3,
        prompt_tokens: 28120,
        completion_tokens: 2380,
      });
      return;
    }
    log('llm: 完成（map-reduce，5 次调用，40123/3120 tokens）');
    emit('run-event', {
      event: 'llm_finished',
      mode: 'map-reduce',
      calls: 5,
      prompt_tokens: 40123,
      completion_tokens: 3120,
    });
  });
  push(300, () => {
    const dir = MOCK_PARTIAL ? MOCK_PARTIAL_REPORT_DIR : MOCK_REPORT_DIR;
    log('report: 写入 ' + dir);
    emit('run-event', {
      event: 'report_written',
      paper_id: MOCK_PAPER_ID,
      report_dir: dir,
    });
  });

  const exportFallback = MOCK_EXPORT_MODE === 'fallback';
  const shouldExport =
    settings.export_enabled ||
    exportFallback ||
    MOCK_EXPORT_MODE === 'ok';
  if (shouldExport) {
    push(200, () => {
      if (exportFallback) {
        const reason =
          "PermissionError: [Errno 13] Permission denied: 'D:\\Downloads\\papers\\paper-ethical-review-20261230-101500.md'";
        log('export: 写入失败，已回退留底（' + reason + '）');
        emit('run-event', {
          event: 'export_fallback',
          paper_id: MOCK_PAPER_ID,
          reason,
        });
        return;
      }
      const isFileInput = mockInputPath.toLowerCase().endsWith('.pdf');
      const exportPath = isFileInput
        ? MOCK_EXPORT_DIR +
          '\\sample-paper-ethical-review-20261230-101500.md'
        : 'D:\\Downloads\\papers\\paper-ethical-review-20261230-101500.md';
      log('export: 已导出 ' + exportPath);
      emit('run-event', {
        event: 'report_exported',
        paper_id: MOCK_PAPER_ID,
        path: exportPath,
      });
    });
  }

  if (MOCK_PARTIAL) {
    push(250, () => {
      emit('run-event', {
        event: 'paper_failed',
        paper_id: MOCK_PAPER_ID,
        error:
          '部分批次审查失败，未覆盖：第 2/3 批（sample-paper.pdf 第 5–8 页）',
        partial: true,
        report_dir: MOCK_PARTIAL_REPORT_DIR,
      });
    });
    push(200, () => {
      emit('run-event', { event: 'run_finished', ok: 0, failed: 1, cancelled: false });
      running = false;
      emit('run-exit', { kind: 'review', code: 1, cancelled: false });
    });
  } else {
    push(200, () => {
      emit('run-event', {
        event: 'paper_finished',
        paper_id: MOCK_PAPER_ID,
        status: 'ok',
      });
    });
    push(200, () => {
      emit('run-event', { event: 'run_finished', ok: 1, failed: 0, cancelled: false });
      running = false;
      emit('run-exit', { kind: 'review', code: 0, cancelled: false });
    });
  }

  let offset = 0;
  for (const [delay, action] of steps) {
    offset += delay;
    later(offset, action);
  }
}

interface MockBatchPaper {
  id: string;
  name: string;
  dir: string;
  reportDir: string;
  outcome: 'ok' | 'failed' | 'partial';
}

const MOCK_BATCH_PAPERS: MockBatchPaper[] = [
  {
    id: 'batch-paper-0001',
    name: 'paper-1',
    dir: 'D:\\Downloads\\batch\\paper-1',
    reportDir: 'D:\\Downloads\\reports\\batch-paper-0001',
    outcome: 'ok',
  },
  {
    id: 'batch-paper-0002',
    name: 'paper-2',
    dir: 'D:\\Downloads\\batch\\paper-2',
    reportDir: '',
    outcome: 'failed',
  },
  {
    id: 'batch-paper-0003',
    name: 'paper-3',
    dir: 'D:\\Downloads\\batch\\paper-3',
    reportDir: 'D:\\Downloads\\reports\\batch-paper-0003-partial',
    outcome: 'partial',
  },
];

function runBatchReviewSequence(): void {
  const model = settings.selected_model;
  const pageSets: number[][] = [
    [1, 2, 3, 4],
    [5, 6, 7, 8],
    [9, 10, 11, 12],
  ];
  const steps: Array<[number, () => void]> = [];
  const push = (delay: number, action: () => void): void => {
    steps.push([delay, action]);
  };
  const emitEvent = (payload: Record<string, unknown>): void => {
    emit('run-event', payload);
  };

  push(0, () => {
    log('启动 CLI：类型=review PID=4545 程序=paper-review.exe（浏览器模拟·批量）');
    emitEvent({
      event: 'run_started',
      count: MOCK_BATCH_PAPERS.length,
      papers: MOCK_BATCH_PAPERS.map((paper) => paper.id),
    });
  });

  for (const paper of MOCK_BATCH_PAPERS) {
    push(350, () => {
      log(`discover: 论文 ${paper.name}（${paper.id}）`);
      emitEvent({
        event: 'paper_started',
        paper_id: paper.id,
        source_name: paper.name,
        source_dir: paper.dir,
        files: ['main.pdf', 'supporting_information.pdf'],
      });
    });

    if (paper.outcome === 'failed') {
      push(150, () => {
        log(`extract: 开始抽取文本 main.pdf（${paper.name}）`);
        emitEvent({
          event: 'extract_started',
          paper_id: paper.id,
          file: 'main.pdf',
        });
      });
      push(500, () => {
        const error = '文本抽取失败：PDF 已加密，无法读取内容';
        log(`[错误] 论文处理失败：${paper.id}：${error}`);
        emitEvent({
          event: 'paper_failed',
          paper_id: paper.id,
          error,
          partial: false,
        });
      });
      continue;
    }

    if (paper.outcome === 'partial') {
      push(150, () => {
        log(`extract: 开始抽取文本 main.pdf（${paper.name}）`);
        emitEvent({
          event: 'extract_started',
          paper_id: paper.id,
          file: 'main.pdf',
        });
      });
      push(500, () => {
        log('extract: 完成（local_pypdfium2，12 页）');
        emitEvent({
          event: 'extract_finished',
          paper_id: paper.id,
          file: 'main.pdf',
          backend: 'local_pypdfium2',
          cache_hit: false,
          pages: 12,
        });
      });
      push(150, () => {
        log('llm: 准备审查，模型 ' + model);
        emitEvent({ event: 'llm_started', model });
      });
      push(150, () => {
        log('llm: 切分为 3 批（map-reduce）');
        emitEvent({ event: 'llm_plan', mode: 'map-reduce', batches: 3 });
      });
      for (let index = 1; index <= 3; index += 1) {
        const failedBatch = index === 2;
        push(120, () => {
          log(`llm: 第 ${index}/3 批开始（main.pdf）`);
          emitEvent({
            event: 'batch_started',
            index,
            total: 3,
            document: 'main.pdf',
            pages: pageSets[index - 1],
            cached_hint: false,
          });
        });
        push(420, () => {
          if (failedBatch) {
            log(`llm: 第 ${index}/3 批审查失败，继续后续批次`);
          }
          emitEvent({
            event: 'batch_finished',
            index,
            total: 3,
            status: failedBatch ? 'failed' : 'ok',
            pages: pageSets[index - 1],
            issues: failedBatch ? 0 : 1,
          });
        });
      }
      push(150, () => {
        log('llm: 合并批次结果（成功 2/3 批，失败 1 批）');
        emitEvent({
          event: 'merge_started',
          total: 3,
          succeeded: 2,
          failed: 1,
        });
      });
      push(350, () => {
        emitEvent({ event: 'merge_finished', fallback: false });
      });
      push(150, () => {
        log('llm: 完成（map-reduce，3 次调用，28120/2380 tokens）');
        emitEvent({
          event: 'llm_finished',
          mode: 'map-reduce',
          calls: 3,
          prompt_tokens: 28120,
          completion_tokens: 2380,
        });
      });
      push(250, () => {
        log('report: 写入 ' + paper.reportDir);
        emitEvent({
          event: 'report_written',
          paper_id: paper.id,
          report_dir: paper.reportDir,
        });
      });
      push(250, () => {
        const error = '部分批次审查失败，未覆盖：第 2/3 批（main.pdf 第 5–8 页）';
        log(`[提示] 部分审查完成：${paper.id}，已生成部分报告`);
        emitEvent({
          event: 'paper_failed',
          paper_id: paper.id,
          error,
          partial: true,
          report_dir: paper.reportDir,
        });
      });
      continue;
    }

    push(150, () => {
      log(`extract: 开始抽取文本 main.pdf（${paper.name}）`);
      emitEvent({
        event: 'extract_started',
        paper_id: paper.id,
        file: 'main.pdf',
      });
    });
    push(500, () => {
      log('extract: 完成（local_pypdfium2，8 页）');
      emitEvent({
        event: 'extract_finished',
        paper_id: paper.id,
        file: 'main.pdf',
        backend: 'local_pypdfium2',
        cache_hit: false,
        pages: 8,
      });
    });
    push(150, () => {
      log('llm: 准备审查，模型 ' + model);
      emitEvent({ event: 'llm_started', model });
    });
    push(150, () => {
      log('llm: 采用单次审查模式');
      emitEvent({ event: 'llm_plan', mode: 'single', batches: 1 });
    });
    push(500, () => {
      log('llm: 完成（single，1 次调用，18234/1420 tokens）');
      emitEvent({
        event: 'llm_finished',
        mode: 'single',
        calls: 1,
        prompt_tokens: 18234,
        completion_tokens: 1420,
      });
    });
    push(250, () => {
      log('report: 写入 ' + paper.reportDir);
      emitEvent({
        event: 'report_written',
        paper_id: paper.id,
        report_dir: paper.reportDir,
      });
    });
    push(200, () => {
      if (settings.export_enabled) {
        const exportPath =
          paper.dir + '\\paper-ethical-review-20261230-101500.md';
        log('export: 已导出 ' + exportPath);
        emitEvent({
          event: 'report_exported',
          paper_id: paper.id,
          path: exportPath,
        });
      }
    });
    push(200, () => {
      emitEvent({
        event: 'paper_finished',
        paper_id: paper.id,
        status: 'ok',
      });
    });
  }

  push(250, () => {
    log('运行结束：成功 1 篇，失败 2 篇');
    emitEvent({ event: 'run_finished', ok: 1, failed: 2, cancelled: false });
    running = false;
    emit('run-exit', { kind: 'review', code: 1, cancelled: false });
  });

  let offset = 0;
  for (const [delay, action] of steps) {
    offset += delay;
    later(offset, action);
  }
}

function runExtractSequence(): void {
  const steps: Array<[number, () => void]> = [
    [0, () => {
      log('启动 CLI：类型=extract PID=4343 程序=paper-review.exe（浏览器模拟）');
      emit('run-event', { event: 'run_started', count: 1 });
    }],
    [350, () => {
      emit('run-event', {
        event: 'extract_started',
        paper_id: MOCK_PAPER_ID,
        file: MOCK_FILE,
      });
    }],
    [700, () => {
      log('extract: 完成（local_pypdfium2，12 页）');
      emit('run-event', {
        event: 'extract_finished',
        paper_id: MOCK_PAPER_ID,
        file: MOCK_FILE,
        backend: 'local_pypdfium2',
        cache_hit: true,
        pages: 12,
      });
    }],
    [250, () => {
      emit('run-event', { event: 'run_finished', ok: 1, failed: 0, cancelled: false });
      running = false;
      emit('run-exit', { kind: 'extract', code: 0, cancelled: false });
    }],
  ];
  let offset = 0;
  for (const [delay, action] of steps) {
    offset += delay;
    later(offset, action);
  }
}

/** Mock implementation of `invoke`. */
export async function mockInvoke<T>(
  cmd: string,
  args?: Record<string, unknown>,
): Promise<T> {
  switch (cmd) {
    case 'get_settings':
      return cloneSettings(settings) as T;
    case 'save_settings': {
      const next = (args?.settings ?? {}) as Settings;
      settings = validateSettings(next);
      await delay(250);
      return undefined as T;
    }
    case 'import_certificate': {
      const certPath = String(args?.path ?? '').trim();
      if (certPath.length === 0) {
        throw new Error('证书文件路径不能为空');
      }
      await delay(180);
      settings = validateSettings({
        ...certSettings(),
        cache_dir: settings.cache_dir,
        cache_dir_prompted: settings.cache_dir_prompted,
        export_enabled: settings.export_enabled,
        export_dir: settings.export_dir,
        max_tokens: settings.max_tokens,
      });
      return cloneSettings(settings) as T;
    }
    case 'get_reports_dir':
      return MOCK_REPORTS_DIR as T;
    case 'path_kind': {
      const value = String(args?.path ?? '').trim();
      const lower = value.toLowerCase();
      if (
        lower.length === 0 ||
        lower.includes('missing') ||
        lower.includes('不存在')
      ) {
        return 'missing' as T;
      }
      return (lower.endsWith('.pdf') ? 'file' : 'dir') as T;
    }
    case 'open_folder': {
      const value = String(args?.path ?? '').trim();
      const lower = value.toLowerCase();
      if (
        lower.length === 0 ||
        lower.includes('missing') ||
        lower.includes('不存在')
      ) {
        throw new Error(`路径不存在：${value}`);
      }
      if (lower.endsWith('.pdf')) {
        throw new Error(`不是文件夹：${value}`);
      }
      log(`[模拟] 已用系统文件管理器打开：${value}`);
      return undefined as T;
    }
    case 'uninstall_certificate': {
      await delay(150);
      settings.cert_installed = false;
      return cloneSettings(settings) as T;
    }
    case 'start_review':
    case 'start_extract': {
      if (running) {
        throw new Error('已有任务正在运行，请等待完成或先取消');
      }
      running = true;
      cancelled = false;
      mockInputPath = String(args?.path ?? '');
      if (cmd === 'start_review') {
        if (MOCK_BATCH) {
          runBatchReviewSequence();
        } else {
          runReviewSequence();
        }
      } else {
        runExtractSequence();
      }
      return undefined as T;
    }
    case 'cancel_run': {
      if (!running) {
        throw new Error('当前没有正在运行的任务');
      }
      clearTimers();
      cancelled = true;
      running = false;
      log('已收到取消请求，正在终止子进程');
      emit('run-event', { event: 'run_finished', ok: 0, failed: 0, cancelled: true });
      emit('run-exit', { kind: 'review', code: 130, cancelled: true });
      return undefined as T;
    }
    case 'get_app_version':
      return MOCK_APP_VERSION as T;
    case 'open_url': {
      const url = String(args?.url ?? '');
      if (!url.startsWith(ALLOWED_URL_PREFIX)) {
        throw new Error('不允许打开该链接');
      }
      log(`[模拟] 已在系统浏览器打开：${url}`);
      return undefined as T;
    }
    case 'read_report_markdown': {
      await delay(120);
      const reportDir = String(args?.reportDir ?? args?.report_dir ?? '');
      const batchMatch = /batch-paper-\d+/.exec(reportDir);
      const base = reportDir.includes('partial')
        ? SAMPLE_PARTIAL_REPORT_MARKDOWN
        : SAMPLE_REPORT_MARKDOWN;
      if (batchMatch !== null) {
        return base.split(MOCK_PAPER_ID).join(batchMatch[0]) as T;
      }
      return base as T;
    }
    default:
      throw new Error(`未知命令：${cmd}`);
  }
}

/** Mock implementation of `listen`. */
export function mockListen<T>(
  event: string,
  callback: (payload: T) => void,
): () => void {
  let handlers = listeners.get(event);
  if (handlers === undefined) {
    handlers = new Set<Listener>();
    listeners.set(event, handlers);
  }
  const handler: Listener = (payload) => callback(payload as T);
  handlers.add(handler);
  return () => {
    handlers?.delete(handler);
  };
}

/** Mock implementation of dialog `open`. */
export async function mockOpen(
  options: OpenDialogOptions,
): Promise<string | null> {
  await delay(50);
  if (options.directory === true) {
    if (options.title === '选择缓存目录') {
      return MOCK_CACHE_DIR;
    }
    if (options.title === '选择导出目录') {
      return MOCK_EXPORT_DIR;
    }
    return 'D:\\Downloads\\papers';
  }
  const wantsCert =
    options.filters?.some((item) =>
      item.extensions.some((ext) => ext.toLowerCase() === 'cert'),
    ) ?? false;
  if (wantsCert) {
    return MOCK_CERT_FILE;
  }
  return 'D:\\Downloads\\sample-paper.pdf';
}

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => {
    setTimeout(resolve, ms);
  });
}

const SAMPLE_PARTIAL_REPORT_MARKDOWN = `# 论文伦理审查报告

> **部分审查报告（存在未覆盖页）**：第 2/3 批（sample-paper.pdf 第 5–8 页）审查失败，对应页未纳入审查与合并，结果存在遗漏风险。

- **论文编号**：${MOCK_PAPER_ID}
- **处理时间**：2026-12-30 10:00:00

## 结论

- **风险等级（risk_level）**：medium
- **总体判断**：已覆盖页中存在疑似图像重复使用问题；第 5–8 页未纳入审查，需人工补充核查。

## 问题清单

### [major] 图 3 与图 5 存在疑似重复使用区域

图 3B 与图 5A 的电泳条带形态高度相似，且图中未标注共享对照的说明。

**建议**：提供原始未裁剪图像，并在图注中说明两图关系。

### [minor] 参考文献 12 与 18 疑似重复引用

两条参考文献作者与标题一致，仅年份不同。

**建议**：核对并合并重复条目。

## 审查局限

- 部分批次审查失败，以下页集未纳入合并：第 2/3 批（sample-paper.pdf 第 5–8 页），结果可能遗漏相关问题。
- 本次审查仅基于提供的 PDF 文本，无法核验原始实验数据。

## 运行信息

| 项目 | 数值 |
| --- | --- |
| 模型 | DeepSeek-V4.1-Flash-1214 |
| 模式 | map-reduce |
| 计划批次 | 3 |
| 完成批次 | 2 |
| 批次缓存命中 | 1 |
| 失败批次 | 1 |

> 本报告由自动化工具有限审查生成，最终结论需由人工复核。
`;

const SAMPLE_REPORT_MARKDOWN = `# 论文伦理审查报告

- **论文编号**：${MOCK_PAPER_ID}
- **处理时间**：2026-12-29 10:00:00

## 结论

- **风险等级（risk_level）**：medium
- **总体判断**：该稿件在图像重复使用与作者贡献声明方面存在需要澄清的问题，建议作者在修订阶段补充原始数据与说明。

## 问题清单

### [major] 图 3 与图 5 存在疑似重复使用区域

图 3B 与图 5A 的电泳条带形态高度相似，且图中未标注共享对照的说明。

**证据**：正文第 6 页与第 9 页图注；图像区域在旋转 180° 后条带间距一致。

**建议**：提供原始未裁剪图像，并在图注中说明两图关系。

### [major] 作者贡献声明与实际分工不符

致谢部分提到某作者完成全部统计分析，但作者贡献声明中未列出其统计工作。

**证据**：第 2 页作者贡献声明与致谢段落。

**建议**：统一作者贡献声明与致谢内容，补充 CRediT 分类。

### [minor] 参考文献 12 与 18 疑似重复引用

两条参考文献作者与标题一致，仅年份不同。

**建议**：核对并合并重复条目。

## 审查局限

- 本次审查仅基于提供的 PDF 文本，无法核验原始实验数据。
- 图像比对为人工目检，未进行像素级取证分析。

## 运行信息

| 项目 | 数值 |
| --- | --- |
| 模型 | DeepSeek-V4.1-Flash-1214 |
| 模式 | single |
| 调用次数 | 1 |
| prompt tokens | 18234 |
| completion tokens | 1420 |

> 本报告由自动化工具有限审查生成，最终结论需由人工复核。
`;
