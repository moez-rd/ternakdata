import { useQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { DataGrid } from '@/components/ui/DataGrid'
import { sampleQuery } from '@/features/catalogs/api'
import { fromNamespaceParam, sqlName } from '@/features/catalogs/paths'

export const Route = createFileRoute('/p/$project/catalog/$catalog/namespaces/$namespace/tables/$table/sample')({
  component: SampleData,
})

function SampleData() {
  const { project, catalog, namespace: param, table } = Route.useParams()
  const namespace = fromNamespaceParam(param)
  const sql = `SELECT * FROM ${sqlName(catalog, namespace, table)} LIMIT 100`
  const sample = useQuery(sampleQuery(project, catalog, namespace, table, sql))
  const rows = sample.data?.rows ?? []

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p role="status" className="m-0 text-muted">
          {sample.isFetching
            ? 'Reading the first rows…'
            : sample.data
              ? `The first ${rows.length.toLocaleString()} ${rows.length === 1 ? 'row' : 'rows'}${sample.data.truncated ? '; there are more' : ''}.`
              : null}
        </p>
        <Button type="button" variant="quiet" disabled={sample.isFetching} onClick={() => void sample.refetch()}>
          <Icon name="refresh" />
          Refresh
        </Button>
      </div>
      <ErrorMessage error={sample.error} />
      {sample.data && (
        <DataGrid
          columns={sample.data.columns}
          rows={rows}
          label="Sample data"
          className="mt-4 [&>table]:border-t [&>table]:border-l [&>table]:border-grid"
        />
      )}
    </>
  )
}
