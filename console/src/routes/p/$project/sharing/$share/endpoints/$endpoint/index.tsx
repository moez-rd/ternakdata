import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { Banner } from '@/components/ui/Banner'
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
import { endpointQuery, shareQuery, type EndpointPlace } from '@/features/sharing/api'
import { EndpointCall } from '@/features/sharing/EndpointCall'
import { typeLabel } from '@/features/sharing/endpoints'
import { formatDateTime } from '@/lib/format'

export const Route = createFileRoute('/p/$project/sharing/$share/endpoints/$endpoint/')({
  component: EndpointOverview,
})

function EndpointOverview() {
  const { project, share, endpoint: slug } = Route.useParams()
  const place: EndpointPlace = { project, share, slug }
  const { data: shareRead } = useSuspenseQuery(shareQuery(project, share))
  const { data: endpoint } = useSuspenseQuery(endpointQuery(project, share, slug))

  return (
    <>
      <Details>
        <dt>Slug</dt>
        <dd>
          <code>{endpoint.slug}</code>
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
      {shareRead.protocols.includes('http') ? (
        <EndpointCall
          // Again from empty when its parameters change.
          key={endpoint.updated_at}
          place={place}
          parameters={endpoint.parameters}
          maxRows={endpoint.max_rows}
        />
      ) : (
        <Banner tone="info" className="mb-0">
          The share does not enable HTTP, so this endpoint cannot be called. Enable it in the
          share&apos;s settings.
        </Banner>
      )}
    </>
  )
}
