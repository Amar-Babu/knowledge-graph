import { getJson } from './client'
import type { FactDetail } from '@/types/api'

export function getFact(uuid: string) {
  return getJson<FactDetail>(`/facts/${uuid}`)
}
