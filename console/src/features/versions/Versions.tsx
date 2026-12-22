import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import type { Version } from '@/api/client'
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
import { versionsQuery, type VersionOwner } from '@/features/versions/api'
import { mainFilePath } from '@/features/versions/publishedTarget'
import { PackagesDialog } from '@/features/versions/PackagesDialog'
import { formatBytes, formatDateTime } from '@/lib/format'

/** A target's published versions, the latest first, with the packages of each. */
export function Versions({ owner, current }: { owner: VersionOwner; current: number | null }) {
  const versions = useQuery(versionsQuery(owner))
  const [shown, setShown] = useState<number | null>(null)

  return (
    <>
      <ErrorMessage error={versions.error} />
      {versions.isPending ? (
        <p className="m-0 text-muted">Loading…</p>
      ) : versions.data && versions.data.length === 0 ? (
        <EmptyState title="No version published yet">
          Runs run the version published last. Publish the folder to run it.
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
                      {version.number === current && <Badge tone="ok">current</Badge>}
                    </span>
                  </TableRowHeader>
                  <TableCell className="whitespace-nowrap tabular-nums">
                    {formatDateTime(version.published_at)}
                  </TableCell>
                  <TableCell>{publisherName(version)}</TableCell>
                  <TableCell>
                    <code>{mainFilePath(version.folder, version.main)}</code>
                    <div className="text-sm text-muted">in {version.workspace_name}</div>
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
      <PackagesDialog owner={owner} number={shown} onClose={() => setShown(null)} />
    </>
  )
}

function publisherName(version: Version) {
  const by = version.published_by
  const name = by && (by.display_name ?? by.name ?? by.email)
  return name ?? <span className="text-muted">-</span>
}
