export interface Settings {
  base_url: string;
  api_key: string;
  models: string[];
  selected_model: string;
  supported_efforts: string[];
  selected_effort: string;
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
