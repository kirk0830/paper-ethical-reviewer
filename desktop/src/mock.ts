/**
 * Dev-only mock backend for browser preview (no Tauri runtime).
 *
 * Loaded exclusively via dynamic import from bridge.ts when running under
 * Vite dev server without `__TAURI_INTERNALS__`. Never bundled in production.
 */

import type { OpenDialogOptions } from '@tauri-apps/plugin-dialog';
import { ALL_EFFORTS, type Settings } from './types';

const MOCK_PAPER_ID = 'demo-paper-0001';
const MOCK_REPORT_DIR = 'D:\\Downloads\\reports\\demo-paper-0001';
const MOCK_FILE = 'sample-paper.pdf';

type Listener = (payload: unknown) => void;

const listeners = new Map<string, Set<Listener>>();
const timers = new Set<ReturnType<typeof setTimeout>>();
let running = false;
let cancelled = false;

let settings: Settings = {
  base_url: '',
  api_key: '',
  models: ['DeepSeek-V4.1-Flash-1214'],
  selected_model: 'DeepSeek-V4.1-Flash-1214',
  supported_efforts: [...ALL_EFFORTS],
  selected_effort: '',
};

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
  for (const [delay, action] of steps) {
    later(delay, action);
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
  for (const [delay, action] of steps) {
    later(delay, action);
  }
}

/** Mock implementation of `invoke`. */
export async function mockInvoke<T>(
  cmd: string,
  args?: Record<string, unknown>,
): Promise<T> {
  switch (cmd) {
    case 'get_settings':
      return { ...settings, models: [...settings.models], supported_efforts: [...settings.supported_efforts] } as T;
    case 'save_settings': {
      const next = (args?.settings ?? {}) as Settings;
      const models = next.models
        .map((item) => item.trim())
        .filter((item, index, arr) => item.length > 0 && arr.indexOf(item) === index);
      if (models.length === 0) {
        throw new Error('支持的模型列表不能为空');
      }
      settings = {
        base_url: next.base_url.trim(),
        api_key: next.api_key,
        models,
        selected_model: next.selected_model.trim(),
        supported_efforts: ALL_EFFORTS.filter((effort) =>
          next.supported_efforts.includes(effort),
        ),
        selected_effort: next.selected_effort.trim(),
      };
      await delay(250);
      return undefined as T;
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
