import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { formatDistanceToNow } from 'date-fns'
import { toast } from 'sonner'
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { getBackups, createBackup, restoreBackup } from '@/api/db'
import { formatBytes } from '@/lib/format'
import type { BackupInfo } from '@/types/api'

export function BackupsTable() {
  const queryClient = useQueryClient()
  const [restoreTarget, setRestoreTarget] = useState<BackupInfo | null>(null)
  const [confirmText, setConfirmText] = useState('')

  const { data, isLoading } = useQuery({ queryKey: ['db-backups'], queryFn: getBackups })

  const backupMutation = useMutation({
    mutationFn: createBackup,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['db-backups'] })
      toast.success('Backup created')
    },
    onError: (err: Error) => toast.error(err.message),
  })

  const restoreMutation = useMutation({
    mutationFn: (filename: string) => restoreBackup(filename),
    onSuccess: () => {
      toast.success('Restore started')
      setRestoreTarget(null)
      setConfirmText('')
      queryClient.invalidateQueries({ queryKey: ['db-status'] })
    },
    onError: (err: Error) => toast.error(err.message),
  })

  return (
    <Card>
      <CardHeader>
        <CardTitle>Backups</CardTitle>
      </CardHeader>
      <CardContent>
        {isLoading ? (
          <Skeleton className="h-24 w-full" />
        ) : !data?.length ? (
          <p className="text-sm text-muted-foreground">No backups yet.</p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Filename</TableHead>
                <TableHead>Created</TableHead>
                <TableHead>Size</TableHead>
                <TableHead className="text-right">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.map((b) => (
                <TableRow key={b.filename}>
                  <TableCell className="font-mono text-xs">{b.filename}</TableCell>
                  <TableCell>{formatDistanceToNow(new Date(b.created_at), { addSuffix: true })}</TableCell>
                  <TableCell>{formatBytes(b.size_bytes)}</TableCell>
                  <TableCell className="text-right">
                    <Button variant="outline" size="sm" onClick={() => setRestoreTarget(b)}>
                      Restore
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
      <CardFooter>
        <Button onClick={() => backupMutation.mutate()} disabled={backupMutation.isPending}>
          Create backup now
        </Button>
      </CardFooter>

      <Dialog
        open={restoreTarget !== null}
        onOpenChange={(open) => {
          if (!open) {
            setRestoreTarget(null)
            setConfirmText('')
          }
        }}
      >
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Restore backup</DialogTitle>
            <DialogDescription>
              This will overwrite the current database with{' '}
              <span className="font-mono">{restoreTarget?.filename}</span>. Type{' '}
              <span className="font-mono font-semibold">RESTORE</span> to confirm.
            </DialogDescription>
          </DialogHeader>
          <Input
            value={confirmText}
            onChange={(e) => setConfirmText(e.target.value)}
            placeholder="RESTORE"
          />
          <DialogFooter>
            <Button variant="outline" onClick={() => setRestoreTarget(null)}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={confirmText !== 'RESTORE' || restoreMutation.isPending}
              onClick={() => restoreTarget && restoreMutation.mutate(restoreTarget.filename)}
            >
              Restore
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  )
}
