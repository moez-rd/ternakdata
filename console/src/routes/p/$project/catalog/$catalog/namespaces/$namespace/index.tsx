import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon, type IconName } from '@/components/Icon'
import { DetailPage } from '@/components/templates/DetailPage'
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
import { mayWriteNamespace } from '@/features/catalogs/access'
import {
  catalogQuery,
  namespacesQuery,
  tablesQuery,
  useDeleteNamespace,
  volumesQuery,
} from '@/features/catalogs/api'
import { CreateVolumeDialog } from '@/features/catalogs/dialogs'
import {
  breadcrumb,
  catalogLink,
  fromNamespaceParam,
  namespaceLink,
  tableLink,
  volumeLink,
} from '@/features/catalogs/paths'

export const Route = createFileRoute('/p/$project/catalog/$catalog/namespaces/$namespace/')({
  component: NamespacePage,
})

interface Entry {
  name: string
  kind: 'Namespace' | 'Table' | 'Volume'
  icon: IconName
  link: ReturnType<typeof namespaceLink | typeof tableLink | typeof volumeLink>
}

/** A namespace: what it holds, namespaces first, then tables, then volumes, each by name. */
function NamespacePage() {
  const { project, catalog, namespace: param } = Route.useParams()
  const namespace = fromNamespaceParam(param)
  const navigate = useNavigate()
  const { data: holder } = useSuspenseQuery(catalogQuery(project, catalog))
  const [creating, setCreating] = useState(false)
  const remove = useDeleteNamespace(project, catalog, namespace)
  // Volumes live in namespaces of one level.
  const holdsVolumes = namespace.length === 1

  const children = useQuery(namespacesQuery(project, catalog, namespace))
  const tables = useQuery(tablesQuery(project, catalog, namespace))
  const volumes = useQuery({ ...volumesQuery(project, catalog), enabled: holdsVolumes })
  const parts = holdsVolumes ? [children, tables, volumes] : [children, tables]
  const error = parts.find((part) => part.isError)?.error
  const pending = parts.some((part) => part.isPending)

  const entries: Entry[] = [
    ...(children.data ?? []).map((child) => ({
      name: child.at(-1) ?? '',
      kind: 'Namespace' as const,
      icon: 'folder' as const,
      link: namespaceLink(project, catalog, child),
    })),
    ...(tables.data ?? []).map((table) => ({
      name: table,
      kind: 'Table' as const,
      icon: 'table' as const,
      link: tableLink(project, catalog, namespace, table),
    })),
    ...(holdsVolumes ? (volumes.data ?? []) : [])
      .filter((volume) => volume.namespace === namespace[0])
      .map((volume) => ({
        name: volume.name,
        kind: 'Volume' as const,
        icon: 'volume' as const,
        link: volumeLink(project, catalog, volume.namespace, volume.name),
      })),
  ]

  const createVolume = holdsVolumes && mayWriteNamespace(holder, namespace) && (
    <Button type="button" onClick={() => setCreating(true)}>
      <Icon name="plus" />
      Create volume
    </Button>
  )

  return (
    <DetailPage
      kind="Namespace"
      breadcrumb={breadcrumb(project, [catalog, ...namespace])}
      title={namespace.join('.')}
      action={entries.length > 0 && createVolume}
      remove={
        mayWriteNamespace(holder, namespace.slice(0, -1))
          ? {
              noun: 'namespace',
              name: namespace.join('.'),
              remove,
              onDeleted: () =>
                void navigate(
                  namespace.length === 1
                    ? catalogLink(project, catalog)
                    : namespaceLink(project, catalog, namespace.slice(0, -1)),
                ),
              children: (
                <p>Only an empty namespace can be deleted: drop its tables and delete its volumes first.</p>
              ),
            }
          : undefined
      }
    >
      {error ? (
        <ErrorMessage error={error} />
      ) : pending ? (
        <p role="status" className="m-0 text-muted">
          Loading…
        </p>
      ) : entries.length === 0 ? (
        <EmptyState title="Empty namespace" action={createVolume}>
          Tables appear here when an ingestion or a transformation writes to{' '}
          <code>{[catalog, ...namespace].join('.')}</code>.
        </EmptyState>
      ) : (
        <Table>
          <TableHead>
            <TableRow>
              <TableColumnHeader>Name</TableColumnHeader>
              <TableColumnHeader>Kind</TableColumnHeader>
            </TableRow>
          </TableHead>
          <TableBody>
            {entries.map((entry) => (
              <TableRow key={`${entry.kind}:${entry.name}`}>
                <TableRowHeader>
                  <Link {...entry.link} className="inline-flex items-center gap-2">
                    <Icon name={entry.icon} className="text-muted" />
                    {entry.name}
                  </Link>
                </TableRowHeader>
                <TableCell className="text-muted">{entry.kind}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {holdsVolumes && (
        <CreateVolumeDialog
          project={project}
          catalog={catalog}
          namespace={namespace[0]}
          open={creating}
          onOpenChange={setCreating}
        />
      )}
    </DetailPage>
  )
}
