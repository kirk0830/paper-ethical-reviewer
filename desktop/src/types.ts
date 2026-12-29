export interface ModelEntry {
  name: string;
  efforts: string[];
  context_windows: string[];
}

export interface Settings {
  base_url: string;
  api_key: string;
  models: ModelEntry[];
  selected_model: string;
  selected_effort: string;
  selected_context_window: string;
}

export interface RunEventPayload {
  event: string;
  [key: string]: unknown;
}

export interface RunExitPayload {
  kind: string;
  code: number;
  cancelled: boolean;
}

export const ALL_EFFORTS: readonly string[] = [
  'low',
  'medium',
  'high',
  'xhigh',
  'max',
];

export const CONTEXT_WINDOWS: readonly string[] = ['200K', '400K', '1M'];

export const DEFAULT_CONTEXT_WINDOW = '400K';
