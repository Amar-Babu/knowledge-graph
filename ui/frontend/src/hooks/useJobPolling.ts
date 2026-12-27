import { useEffect, useRef, useState } from 'react'
import { getJob } from '@/api/jobs'
import type { Job } from '@/types/api'

interface UseJobPollingOptions {
  onDone?: (job: Job) => void
  onError?: (job: Job) => void
  intervalMs?: number
}

export function useJobPolling(jobId: string | null, options: UseJobPollingOptions = {}) {
  const [job, setJob] = useState<Job | null>(null)
  const { onDone, onError, intervalMs = 1500 } = options
  const callbacksRef = useRef({ onDone, onError })
  callbacksRef.current = { onDone, onError }

  useEffect(() => {
    if (!jobId) {
      setJob(null)
      return
    }

    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | null = null

    async function poll() {
      try {
        const result = await getJob(jobId!)
        if (cancelled) return
        setJob(result)
        if (result.status === 'done') {
          callbacksRef.current.onDone?.(result)
          return
        }
        if (result.status === 'error') {
          callbacksRef.current.onError?.(result)
          return
        }
        timer = setTimeout(poll, intervalMs)
      } catch {
        if (!cancelled) timer = setTimeout(poll, intervalMs)
      }
    }

    poll()

    return () => {
      cancelled = true
      if (timer) clearTimeout(timer)
    }
  }, [jobId, intervalMs])

  return job
}
