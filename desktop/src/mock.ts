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
const MOCK_FILE = 'sample-paper.pdf';
const MOCK_CERT_FILE = 'D:\\Downloads\\paper-review-config.cert';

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
  ocr: defaultOcr(),
  vision_enabled: true,
  vision_dpi: DEFAULT_VISION_DPI,
  forensics_enabled: false,
  forensics_vision_base_url: '',
  forensics_vision_model: '',
  cert_installed: false,
};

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
  if (models.length === 0) {
    return {
      base_url: baseUrl,
      api_key: apiKey,
      models,
      selected_model: '',
      selected_effort: '',
      selected_context_window: '',
      ocr,
      vision_enabled: visionEnabled,
      vision_dpi: visionDpi,
      forensics_enabled: forensicsEnabled,
      forensics_vision_base_url: forensicsVisionBaseUrl,
      forensics_vision_model: forensicsVisionModel,
      cert_installed: certInstalled,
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
    ocr,
    vision_enabled: visionEnabled,
    vision_dpi: visionDpi,
    forensics_enabled: forensicsEnabled,
    forensics_vision_base_url: forensicsVisionBaseUrl,
    forensics_vision_model: forensicsVisionModel,
    cert_installed: certInstalled,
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
  const steps: Array<[number, () => void]> = [
    [0, () => {
      log('启动 CLI：类型=review PID=4242 程序=paper-review.exe（浏览器模拟）');
      emit('run-event', { event: 'run_started', count: 1 });
    }],
    [350, () => {
      log('discover: 1 篇论文待处理');
      emit('run-event', { event: 'paper_started', paper_id: MOCK_PAPER_ID });
    }],
    [300, () => {
      log('extract: 开始抽取文本 ' + MOCK_FILE);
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
        cache_hit: false,
        pages: 12,
      });
    }],
    [300, () => {
      log('llm: 开始审查，模型 ' + model);
      emit('run-event', {
        event: 'llm_started',
        paper_id: MOCK_PAPER_ID,
        model,
      });
    }],
    [800, () => {
      log('llm: 完成（single，1 次调用，18234/1420 tokens）');
      emit('run-event', {
        event: 'llm_finished',
        paper_id: MOCK_PAPER_ID,
        mode: 'single',
        calls: 1,
        prompt_tokens: 18234,
        completion_tokens: 1420,
      });
    }],
    [300, () => {
      log('report: 写入 ' + MOCK_REPORT_DIR);
      emit('run-event', {
        event: 'report_written',
        paper_id: MOCK_PAPER_ID,
        report_dir: MOCK_REPORT_DIR,
      });
    }],
    [200, () => {
      emit('run-event', {
        event: 'paper_finished',
        paper_id: MOCK_PAPER_ID,
        status: 'ok',
      });
    }],
    [200, () => {
      emit('run-event', {
        event: 'run_finished',
        ok: 1,
        failed: 0,
        cancelled: false,
      });
      running = false;
      emit('run-exit', { kind: 'review', code: 0, cancelled: false });
    }],
  ];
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
      settings = validateSettings(certSettings());
      return cloneSettings(settings) as T;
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
      if (cmd === 'start_review') {
        runReviewSequence();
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
    case 'read_report_markdown':
      await delay(120);
      return SAMPLE_REPORT_MARKDOWN as T;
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
