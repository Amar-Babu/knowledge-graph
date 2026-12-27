import { useQuery } from '@tanstack/react-query'
import { getDbStatus } from '@/api/db'
import { DbStatusCard } from '@/components/database/DbStatusCard'
import { BackupsTable } from '@/components/database/BackupsTable'
import { ExportPanel } from '@/components/database/ExportPanel'
import { ImportPanel } from '@/components/database/ImportPanel'
import { BackendUnreachable } from '@/components/BackendUnreachable'
import { Skeleton } from '@/components/ui/skeleton'

export function Database() {
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['db-status'],
    queryFn: getDbStatus,
    retry: false,
  })

  if (isError) {
    return <BackendUnreachable onRetry={() => refetch()} />
  }

  return (
    <div className="h-full overflow-y-auto p-6">
      <h1 className="text-xl font-semibold">Database</h1>
      <p className="mt-1 text-sm text-muted-foreground">
        Manage the Neo4j container, backups, and data import/export.
      </p>

      <div className="mt-6 space-y-4">
        {isLoading || !data ? <Skeleton className="h-40 w-full" /> : <DbStatusCard status={data} />}

        <BackupsTable />

        <div className="grid gap-4 md:grid-cols-2">
          <ExportPanel />
          <ImportPanel />
        </div>
      </div>
    </div>
  )
}
