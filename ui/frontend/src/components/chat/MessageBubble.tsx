import { AlertCircle } from 'lucide-react'
import type { ChatMessage } from '@/types/chat'
import { Markdown } from './Markdown'
import { CitationChips } from './CitationChips'
import { ThinkingIndicator } from './ThinkingIndicator'
import { cn } from '@/lib/utils'

export function MessageBubble({ message }: { message: ChatMessage }) {
  const isUser = message.role === 'user'
  const isError = message.status === 'error'
  const showThinking = message.status === 'streaming' && message.content.length === 0

  return (
    <div className={cn('flex w-full', isUser ? 'justify-end' : 'justify-start')}>
      <div
        className={cn(
          'max-w-[85%] rounded-2xl px-4 py-2.5 text-sm',
          isUser && 'bg-primary text-primary-foreground',
          !isUser && !isError && 'bg-muted',
          isError && 'border border-destructive/50 bg-destructive/10 text-destructive-foreground',
        )}
      >
        {isUser ? (
          <p className="whitespace-pre-wrap">{message.content}</p>
        ) : showThinking ? (
          <ThinkingIndicator />
        ) : (
          <>
            <Markdown content={message.content} />
            {isError && (
              <div className="mt-2 flex items-start gap-2 text-sm text-destructive">
                <AlertCircle className="mt-0.5 size-4 shrink-0" />
                <span>{message.errorMessage}</span>
              </div>
            )}
            {message.citations && <CitationChips citations={message.citations} />}
          </>
        )}
      </div>
    </div>
  )
}
