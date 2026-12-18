import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { Details } from '@/components/ui/Details'
import {
  Table,
  TableBody,
  TableCell,
  TableColumnHeader,
  TableHead,
  TableRow,
  TableRowHeader,
} from '@/components/ui/Table'
import { tableQuery } from '@/features/catalogs/api'
import { fromNamespaceParam } from '@/features/catalogs/paths'
import { formatDateTime } from '@/lib/format'

export const Route = createFileRoute('/p/$project/catalog/$catalog/namespaces/$namespace/tables/$table/details')({
  component: TableDetails,
})

function TableDetails() {
  const { project, catalog, namespace, table: name } = Route.useParams()
  const { data: table } = useSuspenseQuery(tableQuery(project, catalog, fromNamespaceParam(namespace), name))
  const snapshot = table.current_snapshot
  const properties = Object.entries(table.properties).sort(([a], [b]) => a.localeCompare(b))

  return (
    <>
      <Details>
        <dt>In queries</dt>
        <dd>
          <code>{table.sql_name}</code>
        </dd>
        <dt>Rows</dt>
        <dd>{snapshot ? (snapshot.total_records?.toLocaleString() ?? '-') : '0'}</dd>
        <dt>Last change</dt>
        <dd>
          {snapshot ? (
            <>
              {formatDateTime(snapshot.committed_at)}
              {snapshot.operation && <span className="text-muted"> ({snapshot.operation})</span>}
            </>
          ) : (
            '-'
          )}
        </dd>
        <dt>Snapshots</dt>
        <dd>{table.snapshot_count.toLocaleString()}</dd>
        <dt>Partitioned by</dt>
        <dd>{table.partitioning.length > 0 ? <code>{table.partitioning.join(', ')}</code> : '-'}</dd>
        <dt>Format</dt>
        <dd>Iceberg v{table.format_version}</dd>
        <dt>Location</dt>
        <dd>
          <code>{table.location}</code>
        </dd>
      </Details>
      {properties.length > 0 && (
        <section className="flex flex-col gap-2">
          <h2 className="m-0">Properties</h2>
          <Table>
            <TableHead>
              <TableRow>
                <TableColumnHeader>Key</TableColumnHeader>
                <TableColumnHeader>Value</TableColumnHeader>
              </TableRow>
            </TableHead>
            <TableBody>
              {properties.map(([key, value]) => (
                <TableRow key={key}>
                  <TableRowHeader className="font-normal">{key}</TableRowHeader>
                  <TableCell className="wrap-anywhere">{value}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </section>
      )}
    </>
  )
}
