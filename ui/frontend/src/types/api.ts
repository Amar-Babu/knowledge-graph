export type FactCategory =
  | 'decision'
  | 'lesson'
  | 'problem'
  | 'solution'
  | 'convention'
  | 'workaround'
  | 'adr'
  | 'other'

export interface Citation {
  tag: string
  uuid: string
  fact: string
  category: FactCategory | null
  valid_at: string | null
  invalid_at: string | null
  usage_count: number
  file_ref?: string | null
  vault_file_url?: string | null
}

export interface QueryRequest {
  question: string
  stream: boolean
  group_ids?: string[]
}

export interface QueryResponse {
  answer: string
  citations: Citation[]
}

export interface EntitySummary {
  name: string
  summary?: string | null
}

export interface EpisodeSnippet {
  uuid: string
  name: string
  content_snippet: string
}

export interface FactDetail {
  uuid: string
  fact: string
  category: FactCategory | null
  pinned: boolean
  valid_at: string | null
  invalid_at: string | null
  usage_count: number
  source_entity?: EntitySummary | null
  target_entity?: EntitySummary | null
  episodes: EpisodeSnippet[]
  file_ref?: string | null
  vault_file_url?: string | null
}

export interface AppConfig {
  model: string
  retrieval: {
    top_k_facts: number
    top_k_nodes: number
    group_ids: string[]
  }
  system_pre_prompt?: string | null
}

export interface UpdateConfigRequest {
  model?: string
}

export interface ModelTestResult {
  ok: boolean
  latency_ms: number
  message?: string
}

export type JobStatus = 'pending' | 'running' | 'done' | 'error'

export interface Job {
  id: string
  status: JobStatus
  progress: string
  log: string[]
  result?: unknown
  error?: string
}

export interface JobHandle {
  job_id: string
}

export interface DbStatus {
  container: {
    name: string
    running: boolean
    image: string
    ports: number[]
  }
  volume: {
    name: string
    size_bytes: number
  }
  counts: {
    entities: number
    facts: number
    episodes: number
  }
}

export interface BackupInfo {
  filename: string
  created_at: string
  size_bytes: number
}

export interface ExportInfo {
  filename: string
  created_at: string
  size_bytes: number
}

export type ExportFormat = 'cypher' | 'json'

export interface ExportRequest {
  format: ExportFormat
  project?: string
}

export interface ExportResponseBody {
  filename: string
}

export interface ImportRequest {
  filename: string
  group?: string
  confirm: true
}

export interface PrePromptSettings {
  value: string
  is_default: boolean
}
