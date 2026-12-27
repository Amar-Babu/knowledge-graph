import type { Citation } from './api'

export type ChatMessageStatus = 'streaming' | 'done' | 'error'

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  citations?: Citation[]
  status?: ChatMessageStatus
  errorMessage?: string
}
