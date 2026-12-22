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
import { RunAsLink } from '@/features/service-accounts/RunAs'
import { endpointQuery } from '@/features/sharing/api'
import { CollectionLinks } from '@/features/sharing/CollectionLinks'
import { EndpointCall } from '@/features/sharing/EndpointCall'
import { typeLabel } from '@/features/sharing/endpoints'
import { formatDateTime } from '@/lib/format'

export const Route = createFileRoute('/p/$project/sharing/endpoints/$endpoint/')({
  component: EndpointOverview,
})

function EndpointOverview() {
  const { project, endpoint: id } = Route.useParams()
  const { data: endpoint } = useSuspenseQuery(endpointQuery(project, id))

  return (
    <>
      <Details>
        <dt>Collections</dt>
        <dd>
          {endpoint.collections.length === 0 ? (
            <span className="text-muted">
              None: only the project&apos;s members can call it
            </span>
          ) : (
            <CollectionLinks project={project} collections={endpoint.collections} />
          )}
        </dd>
        <dt>Runs as</dt>
        <dd>
          <RunAsLink project={project} account={endpoint.run_as} />
        </dd>
        <dt>Most rows</dt>
        <dd>{endpoint.max_rows.toLocaleString()} per call</dd>
        <dt>Created</dt>
        <dd>{formatDateTime(endpoint.created_at)}</dd>
        <dt>Updated</dt>
        <dd>{formatDateTime(endpoint.updated_at)}</dd>
      </Details>
      <pre className="m-0 max-h-[50vh] overflow-auto rounded-md border border-border bg-bg p-3 text-xs leading-relaxed whitespace-pre-wrap wrap-anywhere">
        {endpoint.sql}
      </pre>
      {endpoint.parameters.length > 0 && (
        <Table className="min-w-[36rem]">
          <TableHead>
            <TableRow>
              <TableColumnHeader>Parameter</TableColumnHeader>
              <TableColumnHeader>Type</TableColumnHeader>
              <TableColumnHeader>Default</TableColumnHeader>
              <TableColumnHeader>Description</TableColumnHeader>
            </TableRow>
          </TableHead>
          <TableBody>
            {endpoint.parameters.map((parameter) => (
              <TableRow key={parameter.name}>
                <TableRowHeader>
                  <code>{parameter.name}</code>
                </TableRowHeader>
                <TableCell>{typeLabel(parameter.type)}</TableCell>
                <TableCell>
                  {parameter.default === null || parameter.default === undefined ? (
                    <span className="text-muted">required</span>
                  ) : (
                    <code>{parameter.default}</code>
                  )}
                </TableCell>
                <TableCell>
                  {parameter.description || <span className="text-muted">-</span>}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      <EndpointCall
        // Again from empty when its parameters change.
        key={endpoint.updated_at}
        place={{ project, id }}
        parameters={endpoint.parameters}
        maxRows={endpoint.max_rows}
      />
    </>
  )
}
