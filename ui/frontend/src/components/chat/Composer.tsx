import { useState, type KeyboardEvent } from 'react'
import { Send, Square } from 'lucide-react'
import { Textarea } from '@/components/ui/textarea'
import { Button } from '@/components/ui/button'

export function Composer({
  isStreaming,
  onSend,
  onStop,
}: {
  isStreaming: boolean
  onSend: (question: string) => void
  onStop: () => void
}) {
  const [value, setValue] = useState('')

  const submit = () => {
    if (!value.trim() || isStreaming) return
    onSend(value)
    setValue('')
  }

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      submit()
    }
  }

  return (
    <div className="flex items-end gap-2 border-t bg-background p-3">
      <Textarea
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={handleKeyDown}
        placeholder="Ask a question about your knowledge graph..."
        className="max-h-40 min-h-11 flex-1 resize-none"
        rows={1}
      />
      {isStreaming ? (
        <Button variant="destructive" size="icon" onClick={onStop} aria-label="Stop">
          <Square className="size-4" />
        </Button>
      ) : (
        <Button size="icon" onClick={submit} disabled={!value.trim()} aria-label="Send">
          <Send className="size-4" />
        </Button>
      )}
    </div>
  )
}
