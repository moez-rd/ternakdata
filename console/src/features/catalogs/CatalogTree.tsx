import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useState } from 'react'
import { namespacesQuery, tablesQuery } from '@/features/catalogs/api'
import { volumesQuery } from '@/features/catalogs/api'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@/components/ui/Collapsible'
import { EmptyState } from '@/components/ui/EmptyState'

// Top-level namespaces open at once when there are this many or fewer.
const OPEN_UP_TO = 5

/**
 * The namespaces of a catalog and the tables and volumes in them. A namespace's contents are read from
 * the catalog server when it is opened, so a large catalog costs nothing until explored.
 */
export function CatalogTree({ projectSlug, catalog }: { projectSlug: string; catalog: string }) {
  const top = useQuery(namespacesQuery(projectSlug, catalog, []))

  if (top.isPending) {
    return <p className="text-muted">Reading the catalog…</p>
  }
  if (top.isError) {
    return <ErrorMessage error={top.error} />
  }
  if (top.data.length === 0) {
    return (
      <EmptyState title="No namespaces">
        An ingestion creates its namespace on its first run, and a new volume its own;{' '}
        <code>CREATE NAMESPACE</code> in a query does too.
      </EmptyState>
    )
  }
  return (
    <ul className="m-0 list-none p-0">
      {top.data.map((namespace) => (
        <NamespaceItem
          key={namespace.join('.')}
          projectSlug={projectSlug}
          catalog={catalog}
          namespace={namespace}
          defaultOpen={top.data.length <= OPEN_UP_TO}
        />
      ))}
    </ul>
  )
}

function NamespaceItem({
  projectSlug,
  catalog,
  namespace,
  defaultOpen,
}: {
  projectSlug: string
  catalog: string
  namespace: string[]
  defaultOpen: boolean
}) {
  const [open, setOpen] = useState(defaultOpen)

  return (
    <li className="my-1">
      <Collapsible open={open} onOpenChange={setOpen}>
        <CollapsibleTrigger>
          <Icon name={open ? 'chevron-down' : 'chevron-right'} className="text-muted" />
          <Icon name={open ? 'folder-open' : 'folder'} className="text-muted" />
          {namespace.at(-1)}
        </CollapsibleTrigger>
        <CollapsiblePanel>
          {open && (
            <NamespaceContents projectSlug={projectSlug} catalog={catalog} namespace={namespace} />
          )}
        </CollapsiblePanel>
      </Collapsible>
    </li>
  )
}

function NamespaceContents({
  projectSlug,
  catalog,
  namespace,
}: {
  projectSlug: string
  catalog: string
  namespace: string[]
}) {
  const children = useQuery(namespacesQuery(projectSlug, catalog, namespace))
  const tables = useQuery(tablesQuery(projectSlug, catalog, namespace))
  // Every volume of the catalog in one request, shared by its namespaces. Volumes live in
  // single-level namespaces only.
  const allVolumes = useQuery(volumesQuery(projectSlug, catalog))

  if (children.isPending || tables.isPending || allVolumes.isPending) {
    return <p className="my-1 ml-9 text-muted">Reading…</p>
  }
  if (children.isError || tables.isError || allVolumes.isError) {
    return <ErrorMessage error={children.error ?? tables.error ?? allVolumes.error} />
  }
  const volumes = allVolumes.data.filter((volume) => volume.namespace === namespace.join('.'))
  if (children.data.length === 0 && tables.data.length === 0 && volumes.length === 0) {
    return <p className="my-1 ml-9 text-muted">Empty</p>
  }
  return (
    <ul className="m-0 list-none pl-5">
      {children.data.map((child) => (
        <NamespaceItem
          key={child.join('.')}
          projectSlug={projectSlug}
          catalog={catalog}
          namespace={child}
          defaultOpen={false}
        />
      ))}
      {tables.data.map((table) => (
        <li key={table} className="my-1 pl-5.5">
          <Link
            to="/p/$project/catalogs/$catalog/tables/$"
            params={{ project: projectSlug, catalog, _splat: [...namespace, table].join('/') }}
            className="inline-flex items-center gap-1.5"
          >
            <Icon name="table" className="text-muted" />
            {table}
          </Link>
        </li>
      ))}
      {volumes.map((volume) => (
        <li key={volume.id} className="my-1 pl-5.5">
          <Link
            to="/p/$project/catalogs/$catalog/volumes/$namespace/$volume"
            params={{
              project: projectSlug,
              catalog,
              namespace: volume.namespace,
              volume: volume.name,
            }}
            className="inline-flex items-center gap-1.5"
          >
            <Icon name="volume" className="text-muted" />
            {volume.name}
          </Link>
        </li>
      ))}
    </ul>
  )
}
