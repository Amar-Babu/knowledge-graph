import { useCallback, useState } from 'react'
import { toast } from 'sonner'
import { useJobPolling } from './useJobPolling'
import type { Job } from '@/types/api'

export function useJobToast(loadingMessage: string, successMessage: string) {
  const [jobId, setJobId] = useState<string | null>(null)

  const job = useJobPolling(jobId, {
    onDone: () => {
      toast.success(successMessage, { id: jobId ?? undefined })
      setJobId(null)
    },
    onError: (result: Job) => {
      toast.error(result.error ?? result.log.at(-1) ?? 'Job failed', { id: jobId ?? undefined })
      setJobId(null)
    },
  })

  const start = useCallback(
    (id: string) => {
      toast.loading(loadingMessage, { id })
      setJobId(id)
    },
    [loadingMessage],
  )

  return { job, start, isActive: Boolean(jobId) }
}
