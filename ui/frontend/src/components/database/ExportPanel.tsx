import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { exportDb } from '@/api/db'
import type { ExportFormat } from '@/types/api'
import { cn } from '@/lib/utils'

export function ExportPanel() {
  const [format, setFormat] = useState<ExportFormat>('cypher')
  const [project, setProject] = useState('')
  const queryClient = useQueryClient()

  const mutation = useMutation({
    mutationFn: () => exportDb({ format, project: project.trim() || undefined }),
    onSuccess: (res) => {
      toast.success(`Exported to ${res.filename}`)
      queryClient.invalidateQueries({ queryKey: ['db-exports'] })
    },
    onError: (err: Error) => toast.error(err.message),
  })

  return (
    <Card>
      <CardHeader>
        <CardTitle>Export</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-1.5">
          <Label>Format</Label>
          <div className="flex gap-2">
            {(['cypher', 'json'] as const).map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => setFormat(f)}
                className={cn(
                  'rounded-md border px-3 py-1.5 text-sm capitalize',
                  format === f ? 'border-primary bg-primary/10 font-medium' : 'text-muted-foreground',
                )}
              >
                {f}
              </button>
            ))}
          </div>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="export-project">Project (optional)</Label>
          <Input
            id="export-project"
            placeholder="Filter by project / group_id"
            value={project}
            onChange={(e) => setProject(e.target.value)}
          />
        </div>
      </CardContent>
      <CardFooter>
        <Button onClick={() => mutation.mutate()} disabled={mutation.isPending}>
          Export
        </Button>
      </CardFooter>
    </Card>
  )
}
