import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { useState } from 'react'
import type { TransformationVersion } from '@/api/client'
import { ErrorMessage } from '@/components/ErrorMessage'
import { StatusBadge } from '@/components/StatusBadge'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import {
  Table,
  TableBody,
  TableCell,
  TableColumnHeader,
  TableHead,
  TableRow,
  TableRowHeader,
} from '@/components/ui/Table'
import {
  transformationQuery,
  transformationVersionsQuery,
  useCodeSource,
} from '@/features/transformations/api'
import { PackagesDialog } from '@/features/transformations/PackagesDialog'
import { formatBytes, formatDateTime } from '@/lib/format'

export const Route = createFileRoute('/p/$project/transformations/$transformation/versions')({
  component: TransformationVersions,
})

function TransformationVersions() {
  const { project, transformation: slug } = Route.useParams()
  const { data: transformation } = useSuspenseQuery(transformationQuery(project, slug))
  const source = useCodeSource(transformation.code.kind)
  const versions = useQuery({ ...transformationVersionsQuery(project, slug), enabled: source.published })
  const [shown, setShown] = useState<number | null>(null)

  if (!source.published) {
    return (
      <EmptyState title="No versions">
        Runs take the code from {source.title} as it is. Only code from a workspace is published
        in versions.
      </EmptyState>
    )
  }
  return (
    <>
      <ErrorMessage error={versions.error} />
      {versions.isPending ? (
        <p className="m-0 text-muted">Loading…</p>
      ) : versions.data && versions.data.length === 0 ? (
        <EmptyState title="No version published yet">
          Runs run the version an owner published last. Publish the folder from here or from the
          workspace editor.
        </EmptyState>
      ) : (
        versions.data && (
          <Table className="min-w-[40rem]">
            <TableHead>
              <TableRow>
                <TableColumnHeader>Version</TableColumnHeader>
                <TableColumnHeader>Published</TableColumnHeader>
                <TableColumnHeader>By</TableColumnHeader>
                <TableColumnHeader>From</TableColumnHeader>
                <TableColumnHeader className="text-right">Files</TableColumnHeader>
                <TableColumnHeader className="text-right">Size</TableColumnHeader>
                <TableColumnHeader>Packages</TableColumnHeader>
              </TableRow>
            </TableHead>
            <TableBody>
              {versions.data.map((version) => (
                <TableRow key={version.number}>
                  <TableRowHeader className="tabular-nums">
                    <span className="inline-flex items-center gap-2">
                      {version.number}
                      {version.number === transformation.published_version && (
                        <Badge tone="ok">current</Badge>
                      )}
                    </span>
                  </TableRowHeader>
                  <TableCell className="whitespace-nowrap tabular-nums">
                    {formatDateTime(version.published_at)}
                  </TableCell>
                  <TableCell>{publisherName(version)}</TableCell>
                  <TableCell>
                    <code>{version.folder ? `${version.folder}/${version.main}` : version.main}</code>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{version.file_count}</TableCell>
                  <TableCell className="text-right whitespace-nowrap tabular-nums">
                    {formatBytes(version.size)}
                  </TableCell>
                  <TableCell>
                    {version.environment ? (
                      <Button
                        type="button"
                        size="sm"
                        variant="quiet"
                        aria-label={`Packages of version ${version.number}: ${version.environment.status}`}
                        onClick={() => setShown(version.number)}
                      >
                        <StatusBadge status={version.environment.status} />
                      </Button>
                    ) : (
                      <span className="text-muted">-</span>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )
      )}
      <PackagesDialog project={project} slug={slug} number={shown} onClose={() => setShown(null)} />
    </>
  )
}

function publisherName(version: TransformationVersion) {
  const by = version.published_by
  const name = by && (by.display_name ?? by.name ?? by.email)
  return name ?? <span className="text-muted">-</span>
}
