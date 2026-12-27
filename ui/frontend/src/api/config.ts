import { getJson, putJson } from './client'
import type { AppConfig, UpdateConfigRequest } from '@/types/api'

export function getConfig() {
  return getJson<AppConfig>('/config')
}

export function updateConfig(body: UpdateConfigRequest) {
  return putJson<AppConfig>('/config', body)
}
