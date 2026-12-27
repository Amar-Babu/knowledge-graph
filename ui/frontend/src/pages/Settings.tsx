import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Moon, Sun } from 'lucide-react'
import { getPrePrompt, resetPrePrompt, updatePrePrompt } from '@/api/settings'
import { Card, CardContent, CardFooter, CardHeader, CardTitle, CardAction } from '@/components/ui/card'
import { Textarea } from '@/components/ui/textarea'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import { Label } from '@/components/ui/label'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog'
import { BackendUnreachable } from '@/components/BackendUnreachable'
import { useUiStore } from '@/store/useUiStore'

export function Settings() {
  const queryClient = useQueryClient()
  const [value, setValue] = useState('')
  const theme = useUiStore((s) => s.theme)
  const toggleTheme = useUiStore((s) => s.toggleTheme)

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['pre-prompt'],
    queryFn: getPrePrompt,
    retry: false,
  })

  useEffect(() => {
    if (data) setValue(data.value)
  }, [data])

  const saveMutation = useMutation({
    mutationFn: (v: string) => updatePrePrompt(v),
    onSuccess: (res) => {
      queryClient.setQueryData(['pre-prompt'], res)
      toast.success('Pre-prompt saved')
    },
    onError: (err: Error) => toast.error(err.message),
  })

  const resetMutation = useMutation({
    mutationFn: resetPrePrompt,
    onSuccess: (res) => {
      queryClient.setQueryData(['pre-prompt'], res)
      setValue(res.value)
      toast.success('Pre-prompt reset to default')
    },
    onError: (err: Error) => toast.error(err.message),
  })

  if (isError) {
    return <BackendUnreachable onRetry={() => refetch()} />
  }

  const isDirty = data ? value !== data.value : false

  return (
    <div className="h-full overflow-y-auto p-6">
      <h1 className="text-xl font-semibold">Settings</h1>
      <p className="mt-1 text-sm text-muted-foreground">
        Appearance and prompt configuration for the KB Query assistant.
      </p>

      <div className="mt-6 space-y-4">
        <Card>
          <CardHeader>
            <CardTitle>Appearance</CardTitle>
          </CardHeader>
          <CardContent className="flex items-center gap-3">
            {theme === 'dark' ? <Moon className="size-4" /> : <Sun className="size-4" />}
            <Label htmlFor="theme-switch">Dark mode</Label>
            <Switch id="theme-switch" checked={theme === 'dark'} onCheckedChange={toggleTheme} />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Pre-prompt</CardTitle>
            <CardAction>
              {data && !data.is_default && <Badge variant="secondary">modified from default</Badge>}
            </CardAction>
          </CardHeader>
          <CardContent>
            {isLoading || !data ? (
              <Skeleton className="h-64 w-full" />
            ) : (
              <Textarea
                value={value}
                onChange={(e) => setValue(e.target.value)}
                className="min-h-64 font-mono text-sm"
                spellCheck={false}
              />
            )}
          </CardContent>
          <CardFooter className="gap-2">
            <Button
              onClick={() => saveMutation.mutate(value)}
              disabled={!isDirty || saveMutation.isPending}
            >
              Save
            </Button>
            <AlertDialog>
              <AlertDialogTrigger
                render={
                  <Button variant="outline" disabled={resetMutation.isPending}>
                    Reset to default
                  </Button>
                }
              />

              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>Reset pre-prompt?</AlertDialogTitle>
                  <AlertDialogDescription>
                    This discards your customizations and restores the default pre-prompt.
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>Cancel</AlertDialogCancel>
                  <AlertDialogAction onClick={() => resetMutation.mutate()}>Reset</AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          </CardFooter>
        </Card>
      </div>
    </div>
  )
}
