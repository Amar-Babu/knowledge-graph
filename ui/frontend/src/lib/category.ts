import type { FactCategory } from '@/types/api'

export const CATEGORY_DOT: Record<FactCategory, string> = {
  decision: 'bg-blue-500',
  lesson: 'bg-purple-500',
  problem: 'bg-red-500',
  solution: 'bg-green-500',
  convention: 'bg-amber-500',
  workaround: 'bg-orange-500',
  adr: 'bg-indigo-500',
  other: 'bg-gray-400',
}

export const CATEGORY_LABEL: Record<FactCategory, string> = {
  decision: 'Decision',
  lesson: 'Lesson',
  problem: 'Problem',
  solution: 'Solution',
  convention: 'Convention',
  workaround: 'Workaround',
  adr: 'ADR',
  other: 'Other',
}

export function categoryDot(category: FactCategory | null): string {
  return CATEGORY_DOT[category ?? 'other']
}

export function categoryLabel(category: FactCategory | null): string {
  return CATEGORY_LABEL[category ?? 'other']
}
