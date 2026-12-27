import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { getConfig, updateConfig } from '@/api/config'
import { testModel } from '@/api/models'
import { BackendUnreachable } from '@/components/BackendUnreachable'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Skeleton } from '@/components/ui/skeleton'

const MODELS = ['haiku', 'sonnet', 'opus']

export function Models() {
  const queryClient = useQueryClient()
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['config'],
    queryFn: getConfig,
    retry: false,
  })

  const select = useMutation({
    mutationFn: (model: string) => updateConfig({ model }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['config'] }),
    onError: (err: Error) => toast.error(err.message),
  })

  const test = useMutation({
    mutationFn: testModel,
    onSuccess: (res) =>
      res.ok ? toast.success(`Reachable in ${res.latency_ms} ms`) : toast.error(res.message),
    onError: (err: Error) => toast.error(err.message),
  })

  if (isError) {
    return <BackendUnreachable onRetry={() => refetch()} />
  }

  return (
    <div className="h-full overflow-y-auto p-6">
      <h1 className="text-xl font-semibold">Model</h1>
      <p className="mt-1 text-sm text-muted-foreground">
        Which Claude model answers your knowledge-graph questions. Uses your Claude subscription.
      </p>

      <div className="mt-6 grid gap-4 md:grid-cols-3">
        {MODELS.map((model) =>
          isLoading || !data ? (
            <Skeleton key={model} className="h-32 w-full" />
          ) : (
            <Card key={model}>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 capitalize">
                  {model}
                  {data.model === model && <Badge>Active</Badge>}
                </CardTitle>
              </CardHeader>
              <CardContent className="flex gap-2">
                <Button disabled={data.model === model || select.isPending} onClick={() => select.mutate(model)}>
                  Use
                </Button>
                <Button variant="outline" disabled={test.isPending} onClick={() => test.mutate(model)}>
                  Test
                </Button>
              </CardContent>
            </Card>
          ),
        )}
      </div>
    </div>
  )
}
