import { useState } from 'react'
import { FileText } from 'lucide-react'
import type { Citation } from '@/types/api'
import { categoryDot } from '@/lib/category'
import { FactSheet } from './FactSheet'
import { cn } from '@/lib/utils'

export function CitationChips({ citations }: { citations: Citation[] }) {
  const [openUuid, setOpenUuid] = useState<string | null>(null)

  if (!citations.length) return null

  return (
    <>
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        <span className="text-xs text-muted-foreground">Sources ({citations.length})</span>
        {citations.map((c) => (
          <button
            key={c.uuid}
            type="button"
            onClick={() => setOpenUuid(c.uuid)}
            className="inline-flex items-center gap-1.5 rounded-full border bg-card px-2 py-0.5 text-xs font-medium transition-colors hover:bg-accent"
          >
            <span className={cn('size-1.5 rounded-full', categoryDot(c.category))} />
            [{c.tag}]
            {c.file_ref && <FileText className="size-3 text-muted-foreground" />}
          </button>
        ))}
      </div>
      <FactSheet uuid={openUuid} onOpenChange={(open) => !open && setOpenUuid(null)} />
    </>
  )
}
