import { postJson } from './client'
import type { ModelTestResult } from '@/types/api'

export function testModel(model: string) {
  return postJson<ModelTestResult>('/models/test', { model })
}
