import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { importDb } from '@/api/db'

export function ImportPanel() {
  const [filename, setFilename] = useState('')
  const [group, setGroup] = useState('')
  const [confirmed, setConfirmed] = useState(false)

  const mutation = useMutation({
    mutationFn: () => importDb({ filename: filename.trim(), group: group.trim() || undefined, confirm: true }),
    onSuccess: () => {
      toast.success('Import started')
      setFilename('')
      setGroup('')
      setConfirmed(false)
    },
    onError: (err: Error) => toast.error(err.message),
  })

  return (
    <Card>
      <CardHeader>
        <CardTitle>Import</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-1.5">
          <Label htmlFor="import-path">File path</Label>
          <Input
            id="import-path"
            placeholder="/absolute/path/to/export.json"
            value={filename}
            onChange={(e) => setFilename(e.target.value)}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="import-group">Group name (optional)</Label>
          <Input
            id="import-group"
            placeholder="Override group_id on import"
            value={group}
            onChange={(e) => setGroup(e.target.value)}
          />
        </div>
        <div className="flex items-center gap-2">
          <Switch id="import-confirm" checked={confirmed} onCheckedChange={setConfirmed} />
          <Label htmlFor="import-confirm" className="font-normal">
            I understand this will merge data into the running database
          </Label>
        </div>
      </CardContent>
      <CardFooter>
        <Button
          onClick={() => mutation.mutate()}
          disabled={!filename.trim() || !confirmed || mutation.isPending}
        >
          Import
        </Button>
      </CardFooter>
    </Card>
  )
}
