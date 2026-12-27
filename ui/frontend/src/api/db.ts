import { getJson, postJson } from './client'
import type {
  BackupInfo,
  DbStatus,
  ExportInfo,
  ExportRequest,
  ExportResponseBody,
  ImportRequest,
} from '@/types/api'

export function getDbStatus() {
  return getJson<DbStatus>('/db/status')
}

export function getBackups() {
  return getJson<BackupInfo[]>('/db/backups')
}

export function getExports() {
  return getJson<ExportInfo[]>('/db/exports')
}

export function createBackup() {
  return postJson<BackupInfo>('/db/backup', { confirm: true })
}

export function restoreBackup(filename: string) {
  return postJson<{ ok: true }>('/db/restore', { filename, confirm: 'RESTORE' })
}

export function exportDb(body: ExportRequest) {
  return postJson<ExportResponseBody>('/db/export', body)
}

export function importDb(body: ImportRequest) {
  return postJson<{ ok: true }>('/db/import', body)
}

export function startDb() {
  return postJson<{ ok: true }>('/db/start', { confirm: true })
}

export function stopDb() {
  return postJson<{ ok: true }>('/db/stop', { confirm: true })
}
