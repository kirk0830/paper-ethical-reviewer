/** In-app update check against the latest GitHub release (ADR-0022). */

import { invoke, isMockMode } from './bridge';

const RELEASES_LATEST_URL =
  'https://api.github.com/repos/kirk0830/paper-ethical-reviewer/releases/latest';
const REQUEST_TIMEOUT_MS = 10_000;

export type UpdateStatus =
  | 'idle'
  | 'checking'
  | 'uptodate'
  | 'update-available'
  | 'error';

export interface ReleaseInfo {
  version: string;
  notes: string;
  htmlUrl: string;
}

export interface UpdateResult {
  status: UpdateStatus;
  localVersion: string;
  latest: ReleaseInfo | null;
}

export interface ReleasePayload {
  tagName: string;
  body: string;
  htmlUrl: string;
}

export type ReleaseFetcher = () => Promise<ReleasePayload>;

export interface CheckUpdateOptions {
  fetcher?: ReleaseFetcher;
  force?: boolean;
}

let state: UpdateResult = {
  status: 'idle',
  localVersion: '',
  latest: null,
};
let inflight: Promise<UpdateResult> | null = null;
let localVersionCache = '';

function cloneResult(value: UpdateResult): UpdateResult {
  return {
    status: value.status,
    localVersion: value.localVersion,
    latest: value.latest === null ? null : { ...value.latest },
  };
}

function parseSemver(raw: string): [number, number, number] {
  const match = /^(\d+)\.(\d+)\.(\d+)$/.exec(raw.trim());
  if (match === null) {
    throw new Error(`invalid version: ${raw}`);
  }
  return [Number(match[1]), Number(match[2]), Number(match[3])];
}

/**
 * Compares two numeric major.minor.patch versions.
 *
 * Args:
 *   remote: Remote version string, optionally prefixed with "v".
 *   local: Local version string.
 *
 * Returns:
 *   Positive when remote is newer, negative when older, zero when equal.
 */
export function compareVersions(remote: string, local: string): number {
  const remoteParts = parseSemver(remote.replace(/^v/i, ''));
  const localParts = parseSemver(local.replace(/^v/i, ''));
  for (let index = 0; index < 3; index += 1) {
    if (remoteParts[index] !== localParts[index]) {
      return remoteParts[index] - localParts[index];
    }
  }
  return 0;
}

async function fetchLatestRelease(): Promise<ReleasePayload> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => {
    controller.abort();
  }, REQUEST_TIMEOUT_MS);
  try {
    const response = await fetch(RELEASES_LATEST_URL, {
      headers: { Accept: 'application/vnd.github+json' },
      signal: controller.signal,
    });
    if (!response.ok) {
      throw new Error(`release request failed: ${response.status}`);
    }
    const data = (await response.json()) as Record<string, unknown>;
    const tagName = typeof data.tag_name === 'string' ? data.tag_name : '';
    const body = typeof data.body === 'string' ? data.body : '';
    const htmlUrl = typeof data.html_url === 'string' ? data.html_url : '';
    if (tagName.length === 0 || htmlUrl.length === 0) {
      throw new Error('release payload incomplete');
    }
    return { tagName, body, htmlUrl };
  } finally {
    window.clearTimeout(timer);
  }
}

async function defaultFetcher(): Promise<ReleasePayload> {
  if (import.meta.env.DEV && isMockMode()) {
    const mock = await import('./mock');
    return mock.mockFetchLatestRelease();
  }
  return fetchLatestRelease();
}

/**
 * Reads the current application version via the Rust package info.
 *
 * Returns:
 *   Version string without prefix, cached for the session.
 */
export async function getLocalVersion(): Promise<string> {
  if (localVersionCache.length > 0) {
    return localVersionCache;
  }
  const version = await invoke<string>('get_app_version');
  const trimmed = version.trim();
  if (trimmed.length === 0) {
    throw new Error('empty app version');
  }
  localVersionCache = trimmed;
  return trimmed;
}

/**
 * Returns the latest update check result held in session memory.
 *
 * Returns:
 *   Snapshot of the current update state.
 */
export function getUpdateState(): UpdateResult {
  return cloneResult(state);
}

/**
 * Checks whether a newer release exists.
 *
 * Args:
 *   options: Optional injected fetcher and force flag.
 *
 * Returns:
 *   Update result; never rejects (failures resolve with status "error").
 */
export function checkForUpdate(
  options: CheckUpdateOptions = {},
): Promise<UpdateResult> {
  if (inflight !== null) {
    return inflight;
  }
  const settled =
    state.status === 'uptodate' || state.status === 'update-available';
  if (!options.force && settled) {
    return Promise.resolve(cloneResult(state));
  }
  state = { ...state, status: 'checking' };
  const fetcher = options.fetcher ?? defaultFetcher;
  inflight = (async (): Promise<UpdateResult> => {
    try {
      const [localVersion, payload] = await Promise.all([
        getLocalVersion(),
        fetcher(),
      ]);
      const version = payload.tagName.replace(/^v/i, '').trim();
      const diff = compareVersions(version, localVersion);
      const latest: ReleaseInfo = {
        version,
        notes: payload.body,
        htmlUrl: payload.htmlUrl,
      };
      state = {
        status: diff > 0 ? 'update-available' : 'uptodate',
        localVersion,
        latest,
      };
    } catch {
      state = { status: 'error', localVersion: state.localVersion, latest: null };
    } finally {
      inflight = null;
    }
    return cloneResult(state);
  })();
  return inflight;
}

/**
 * Restores the initial idle state (used by dev tooling only).
 */
export function resetUpdateState(): void {
  state = { status: 'idle', localVersion: '', latest: null };
  inflight = null;
}
