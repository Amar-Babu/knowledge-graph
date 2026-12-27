import { useQuery } from '@tanstack/react-query'
import { getConfig } from '@/api/config'
import { Badge } from '@/components/ui/badge'

export function ScopeBadge() {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['config'],
    queryFn: getConfig,
    retry: false,
  })

  if (isLoading) return null
  if (isError || !data) {
    return (
      <Badge variant="outline" className="text-muted-foreground">
        scope: unknown
      </Badge>
    )
  }

  return <Badge variant="secondary">scope: {data.retrieval.group_ids.join(', ') || 'all'}</Badge>
}
