import { getJson, postJson, putJson } from './client'
import type { PrePromptSettings } from '@/types/api'

export function getPrePrompt() {
  return getJson<PrePromptSettings>('/settings/pre-prompt')
}

export function updatePrePrompt(value: string) {
  return putJson<PrePromptSettings>('/settings/pre-prompt', { value })
}

export function resetPrePrompt() {
  return postJson<PrePromptSettings>('/settings/pre-prompt/reset')
}
