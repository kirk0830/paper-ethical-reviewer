/**
 * Thin bridge over Tauri APIs with a dev-only in-memory mock fallback.
 *
 * In production builds `import.meta.env.DEV` is statically replaced with
 * `false`, so the dynamic `import('./mock')` branch is eliminated by
 * tree-shaking.
 */

import { invoke as tauriInvoke } from '@tauri-apps/api/core';
import { listen as tauriListen } from '@tauri-apps/api/event';
import { open as tauriOpen } from '@tauri-apps/plugin-dialog';
import type { OpenDialogOptions } from '@tauri-apps/plugin-dialog';

export type UnlistenFn = () => void;

type MockModule = typeof import('./mock');

let mockModule: MockModule | null = null;
let mockLoading: Promise<MockModule> | null = null;

function useMock(): boolean {
  return import.meta.env.DEV && !('__TAURI_INTERNALS__' in window);
}

/**
 * Reports whether the browser-preview mock bridge is active.
 *
 * Returns:
 *   True in Vite dev preview without a Tauri runtime.
 */
export function isMockMode(): boolean {
  return useMock();
}

async function loadMock(): Promise<MockModule> {
  if (mockModule !== null) {
    return mockModule;
  }
  if (mockLoading === null) {
    mockLoading = import('./mock').then((loaded) => {
      mockModule = loaded;
      return loaded;
    });
  }
  return mockLoading;
}

/**
 * Invokes a Tauri command (or its mock implementation in browser preview).
 *
 * Args:
 *   cmd: Tauri command name.
 *   args: Command arguments.
 *
 * Returns:
 *   Command result.
 */
export async function invoke<T>(
  cmd: string,
  args?: Record<string, unknown>,
): Promise<T> {
  if (useMock()) {
    const mock = await loadMock();
    return mock.mockInvoke<T>(cmd, args);
  }
  return tauriInvoke<T>(cmd, args);
}

/**
 * Subscribes to a Tauri event.
 *
 * Args:
 *   event: Event name.
 *   callback: Handler receiving the event payload.
 *
 * Returns:
 *   Unlisten function.
 */
export async function listen<T>(
  event: string,
  callback: (payload: T) => void,
): Promise<UnlistenFn> {
  if (useMock()) {
    const mock = await loadMock();
    return mock.mockListen<T>(event, callback);
  }
  return tauriListen<T>(event, (eventPayload) => {
    callback(eventPayload.payload);
  });
}

/**
 * Opens a native file or folder dialog.
 *
 * Args:
 *   options: Dialog options (filters or directory mode).
 *
 * Returns:
 *   Selected path, or null when cancelled.
 */
export async function openDialog(
  options: OpenDialogOptions,
): Promise<string | null> {
  if (useMock()) {
    const mock = await loadMock();
    return mock.mockOpen(options);
  }
  const selected = await tauriOpen(options);
  if (typeof selected === 'string' && selected.length > 0) {
    return selected;
  }
  return null;
}
