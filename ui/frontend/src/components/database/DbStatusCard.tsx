import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { startDb, stopDb } from '@/api/db'
import { formatBytes } from '@/lib/format'
import type { DbStatus } from '@/types/api'
import { cn } from '@/lib/utils'

export function DbStatusCard({ status }: { status: DbStatus }) {
  const [confirmAction, setConfirmAction] = useState<'start' | 'stop' | null>(null)
  const queryClient = useQueryClient()

  const mutation = useMutation({
    mutationFn: (action: 'start' | 'stop') => (action === 'start' ? startDb() : stopDb()),
    onSuccess: (_, action) => {
      queryClient.invalidateQueries({ queryKey: ['db-status'] })
      toast.success(action === 'start' ? 'Database starting' : 'Database stopping')
      setConfirmAction(null)
    },
    onError: (err: Error) => toast.error(err.message),
  })

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <span className={cn('size-2.5 rounded-full', status.container.running ? 'bg-green-500' : 'bg-gray-400')} />
          Database
        </CardTitle>
      </CardHeader>
      <CardContent className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-3">
        <Info label="Status" value={status.container.running ? 'Running' : 'Stopped'} />
        <Info label="Image" value={status.container.image} />
        <Info label="Ports" value={status.container.ports.join(', ') || '—'} />
        <Info label="Volume" value={status.volume.name} />
        <Info label="Volume size" value={formatBytes(status.volume.size_bytes)} />
        <Info label="Entities" value={status.counts.entities.toLocaleString()} />
        <Info label="Facts" value={status.counts.facts.toLocaleString()} />
        <Info label="Episodes" value={status.counts.episodes.toLocaleString()} />
      </CardContent>
      <CardFooter className="gap-2">
        <Button
          variant="outline"
          size="sm"
          disabled={status.container.running || mutation.isPending}
          onClick={() => setConfirmAction('start')}
        >
          Start
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={!status.container.running || mutation.isPending}
          onClick={() => setConfirmAction('stop')}
        >
          Stop
        </Button>
      </CardFooter>

      <AlertDialog open={confirmAction !== null} onOpenChange={(open) => !open && setConfirmAction(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {confirmAction === 'start' ? 'Start the database?' : 'Stop the database?'}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {confirmAction === 'start'
                ? 'This will start the Neo4j container.'
                : 'This will stop the Neo4j container. Queries will fail while it is down.'}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={() => confirmAction && mutation.mutate(confirmAction)}>
              Confirm
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Card>
  )
}

function Info({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="font-medium">{value}</div>
    </div>
  )
}
