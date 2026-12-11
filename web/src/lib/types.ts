// 与后端 auto_epub/web/schemas.py 一一对应的类型（手写对照，两边同步改）。

export type JobStatus =
  | "queued"
  | "running"
  | "cancelling"
  | "completed"
  | "completed_with_failures"
  | "failed"
  | "cancelled"
  | "interrupted";

export interface ProviderPublic {
  id: string;
  name: string;
  base_url: string;
  model: string;
  masked_key: string;
  has_key: boolean;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface ProviderCreate {
  name: string;
  base_url: string;
  api_key: string;
  model: string;
}

export interface ProviderUpdate {
  name?: string;
  base_url?: string;
  /** 留空 = 不换 Key */
  api_key?: string;
  model?: string;
}

export interface ProviderTestResult {
  ok: boolean;
  error_kind: "auth" | "unsupported" | "unreachable" | "config" | null;
  status: number | null;
}

export interface JobPublic {
  id: string;
  batch_id: string;
  display_name: string;
  target_lang: string;
  provider_id: string | null;
  provider_name: string | null;
  provider_model: string | null;
  status: JobStatus;
  completed_chapters: number;
  total_chapters: number;
  completed_chunks: number;
  total_chunks: number;
  concurrency: number;
  failed_chapters: string[];
  current_stage: string | null;
  current_chapter: number | null;
  current_title: string | null;
  current_chunk: number | null;
  current_total_chunks: number | null;
  error: string | null;
  output_file: string | null;
  has_output: boolean;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface BatchPublic {
  id: string;
  created_at: string;
  target_lang: string;
  provider_id: string | null;
  provider_name: string | null;
  provider_model: string | null;
  concurrency: number;
  jobs: JobPublic[];
}

export type JobEventType =
  | "job_started"
  | "chapter_started"
  | "chunk_started"
  | "chunk_attempt"
  | "chapter_done"
  | "stage_started"
  | "job_done"
  | "job_failed"
  | "job_cancelled";

export interface JobEventPublic {
  seq: number;
  job_id: string;
  type: JobEventType | string;
  ts: string;
  payload: Record<string, unknown>;
}

export interface EventHistoryPublic {
  events: JobEventPublic[];
}

export interface LogTailPublic {
  lines: string[];
  log_file: string | null;
}
