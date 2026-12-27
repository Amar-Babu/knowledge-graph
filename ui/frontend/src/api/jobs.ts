import { getJson } from './client'
import type { Job } from '@/types/api'

export function getJob(id: string) {
  return getJson<Job>(`/jobs/${id}`)
}
