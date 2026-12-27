import { useCallback, useRef, useState } from 'react'
import { toast } from 'sonner'
import { streamQuery } from '@/api/query'
import type { Citation } from '@/types/api'
import type { ChatMessage } from '@/types/chat'

function makeId() {
  return Math.random().toString(36).slice(2, 10)
}

export function useChatController(groupIds: string[]) {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [isStreaming, setIsStreaming] = useState(false)
  const bufferRef = useRef('')
  const flushTimerRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const abortRef = useRef<AbortController | null>(null)
  const activeIdRef = useRef<string | null>(null)

  const stopFlushing = useCallback(() => {
    if (flushTimerRef.current) {
      clearInterval(flushTimerRef.current)
      flushTimerRef.current = null
    }
  }, [])

  const flush = useCallback(() => {
    const id = activeIdRef.current
    if (!id) return
    const content = bufferRef.current
    setMessages((prev) => prev.map((m) => (m.id === id ? { ...m, content } : m)))
  }, [])

  const updateMessage = useCallback((id: string, patch: Partial<ChatMessage>) => {
    setMessages((prev) => prev.map((m) => (m.id === id ? { ...m, ...patch } : m)))
  }, [])

  const send = useCallback(
    async (question: string) => {
      const trimmed = question.trim()
      if (!trimmed || isStreaming) return

      const userMessage: ChatMessage = { id: makeId(), role: 'user', content: trimmed }
      const assistantId = makeId()
      const assistantMessage: ChatMessage = {
        id: assistantId,
        role: 'assistant',
        content: '',
        status: 'streaming',
      }

      setMessages((prev) => [...prev, userMessage, assistantMessage])
      setIsStreaming(true)
      bufferRef.current = ''
      activeIdRef.current = assistantId

      const controller = new AbortController()
      abortRef.current = controller

      flushTimerRef.current = setInterval(flush, 50)

      try {
        await streamQuery(
          { question: trimmed, group_ids: groupIds.length ? groupIds : undefined },
          {
            onToken: (delta) => {
              bufferRef.current += delta
            },
            onCitations: (citations: Citation[]) => {
              updateMessage(assistantId, { citations })
            },
            onDone: () => {
              stopFlushing()
              flush()
              updateMessage(assistantId, { status: 'done' })
              setIsStreaming(false)
            },
            onError: (message) => {
              stopFlushing()
              flush()
              updateMessage(assistantId, { status: 'error', errorMessage: message })
              setIsStreaming(false)
              toast.error(message)
            },
          },
          controller.signal,
        )
      } catch {
        stopFlushing()
        if (!controller.signal.aborted) {
          flush()
          updateMessage(assistantId, {
            status: 'error',
            errorMessage: 'Lost connection to the backend.',
          })
          toast.error('Lost connection to the backend.')
        } else {
          flush()
          updateMessage(assistantId, { status: 'done' })
        }
        setIsStreaming(false)
      }
    },
    [flush, groupIds, isStreaming, stopFlushing, updateMessage],
  )

  const stop = useCallback(() => {
    abortRef.current?.abort()
  }, [])

  return { messages, isStreaming, send, stop }
}
