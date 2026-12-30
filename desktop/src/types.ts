export interface ModelEntry {
  name: string;
  efforts: string[];
  context_windows: string[];
}

export interface MineruCred {
  token: string;
}

export interface PaddleCred {
  api_key: string;
  url: string;
  model: string;
}

export interface OcrConfig {
  mode: string;
  cloud_provider: string;
  fallback_provider: string;
  mineru: MineruCred;
  paddleocr: PaddleCred;
}

export interface Settings {
  base_url: string;
  api_key: string;
  models: ModelEntry[];
  selected_model: string;
  selected_effort: string;
  selected_context_window: string;
  max_tokens: string;
  ocr: OcrConfig;
  vision_enabled: boolean;
  vision_dpi: number;
  forensics_enabled: boolean;
  forensics_vision_base_url: string;
  forensics_vision_model: string;
  cert_installed: boolean;
  cache_dir: string;
  cache_dir_prompted: boolean;
  export_enabled: boolean;
  export_dir: string;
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

export const OCR_MODES: readonly string[] = ['auto', 'always', 'local'];

export const PROVIDERS: readonly string[] = ['mineru', 'paddleocr'];

export const VISION_DPIS: readonly number[] = [100, 150, 200];

export const DEFAULT_VISION_DPI = 150;
