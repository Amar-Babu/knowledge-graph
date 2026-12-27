import { useEffect, useRef } from 'react'
import { useChatController } from '@/hooks/useChatController'
import { useUiStore } from '@/store/useUiStore'
import { MessageBubble } from '@/components/chat/MessageBubble'
import { Composer } from '@/components/chat/Composer'
import { EmptyState } from '@/components/chat/EmptyState'
import { ScopeBadge } from '@/components/chat/ScopeBadge'

export function Chat() {
  const chatGroupIds = useUiStore((s) => s.chatGroupIds)
  const { messages, isStreaming, send, stop } = useChatController(chatGroupIds)
  const scrollRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' })
  }, [messages])

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between border-b px-4 py-2">
        <span className="text-sm font-medium">Chat</span>
        <ScopeBadge />
      </div>

      <div ref={scrollRef} className="flex-1 overflow-y-auto">
        {messages.length === 0 ? (
          <EmptyState onPick={send} />
        ) : (
          <div className="mx-auto flex max-w-3xl flex-col gap-4 p-4">
            {messages.map((m) => (
              <MessageBubble key={m.id} message={m} />
            ))}
          </div>
        )}
      </div>

      <div className="mx-auto w-full max-w-3xl">
        <Composer isStreaming={isStreaming} onSend={send} onStop={stop} />
      </div>
    </div>
  )
}
