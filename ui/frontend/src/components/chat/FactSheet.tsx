import { useQuery } from '@tanstack/react-query'
import { format } from 'date-fns'
import { getFact } from '@/api/facts'
import { categoryDot, categoryLabel } from '@/lib/category'
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetDescription } from '@/components/ui/sheet'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'

function formatDate(value: string | null) {
  if (!value) return null
  try {
    return format(new Date(value), 'MMM d, yyyy p')
  } catch {
    return value
  }
}

export function FactSheet({
  uuid,
  onOpenChange,
}: {
  uuid: string | null
  onOpenChange: (open: boolean) => void
}) {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['fact', uuid],
    queryFn: () => getFact(uuid as string),
    enabled: Boolean(uuid),
  })

  return (
    <Sheet open={Boolean(uuid)} onOpenChange={onOpenChange}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-lg">
        <SheetHeader>
          <SheetTitle>Fact detail</SheetTitle>
          <SheetDescription>Full context for this citation</SheetDescription>
        </SheetHeader>
        <div className="flex flex-col gap-4 px-4 pb-4">
          {isLoading && (
            <div className="space-y-3">
              <Skeleton className="h-5 w-24" />
              <Skeleton className="h-16 w-full" />
              <Skeleton className="h-4 w-1/2" />
            </div>
          )}
          {isError && (
            <p className="text-sm text-destructive">Could not load this fact.</p>
          )}
          {data && (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant="secondary" className="gap-1.5">
                  <span className={cn('size-1.5 rounded-full', categoryDot(data.category))} />
                  {categoryLabel(data.category)}
                </Badge>
                {data.pinned && <Badge variant="outline">Pinned</Badge>}
                <Badge variant="outline">used {data.usage_count}x</Badge>
              </div>

              <p className="text-sm leading-relaxed">{data.fact}</p>

              <div className="grid grid-cols-2 gap-2 text-xs text-muted-foreground">
                <div>
                  <div className="font-medium text-foreground">Valid from</div>
                  {formatDate(data.valid_at) ?? '—'}
                </div>
                <div>
                  <div className="font-medium text-foreground">Invalidated</div>
                  {formatDate(data.invalid_at) ?? 'still valid'}
                </div>
              </div>

              {(data.source_entity || data.target_entity) && (
                <div className="space-y-2 border-t pt-3">
                  <div className="text-xs font-medium text-muted-foreground">Entities</div>
                  {data.source_entity && (
                    <div className="text-sm">
                      <span className="font-medium">{data.source_entity.name}</span>
                      {data.source_entity.summary && (
                        <p className="text-xs text-muted-foreground">
                          {data.source_entity.summary}
                        </p>
                      )}
                    </div>
                  )}
                  {data.target_entity && (
                    <div className="text-sm">
                      <span className="font-medium">{data.target_entity.name}</span>
                      {data.target_entity.summary && (
                        <p className="text-xs text-muted-foreground">
                          {data.target_entity.summary}
                        </p>
                      )}
                    </div>
                  )}
                </div>
              )}

              {data.file_ref && (
                <div className="space-y-2 border-t pt-3">
                  <div className="text-xs font-medium text-muted-foreground">Vault file</div>
                  <div className="flex flex-wrap items-center gap-2">
                    <code className="rounded bg-muted px-1.5 py-0.5 text-xs">{data.file_ref}</code>
                    {data.vault_file_url && (
                      <a
                        href={data.vault_file_url}
                        className="text-xs font-medium text-primary underline-offset-2 hover:underline"
                      >
                        Open in Obsidian
                      </a>
                    )}
                  </div>
                </div>
              )}

              {data.episodes.length > 0 && (
                <div className="space-y-2 border-t pt-3">
                  <div className="text-xs font-medium text-muted-foreground">
                    Source episodes
                  </div>
                  {data.episodes.map((ep) => (
                    <div key={ep.uuid} className="rounded-md border bg-muted/40 p-2">
                      <div className="text-xs font-medium">{ep.name}</div>
                      <p className="mt-1 line-clamp-4 text-xs text-muted-foreground">
                        {ep.content_snippet}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      </SheetContent>
    </Sheet>
  )
}
