import { useQueries, useQuery } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import type { Volume } from '@/api/client'
import { namespacesQuery, tablesQuery, volumesQuery } from '@/features/catalogs/api'
import { copyPath } from '@/features/catalogs/copyPath'
import { Icon } from '@/components/Icon'
import { EmptyState } from '@/components/ui/EmptyState'
import { FilterInput } from '@/components/ui/FilterInput'
import { MenuItem } from '@/components/ui/Menu'
import { Tree, type TreeItem, type TreeStatus } from '@/components/ui/Tree'

// Top-level namespaces open at once when there are this many or fewer.
const OPEN_UP_TO = 5

// Tree ids: a namespace by its levels, a table by its namespace and name, a volume by its id.
const namespaceId = (namespace: string[]) => `n:${JSON.stringify(namespace)}`
const tableId = (namespace: string[], table: string) => `t:${JSON.stringify([...namespace, table])}`
const parseNamespace = (id: string) => JSON.parse(id.slice(2)) as string[]

/**
 * The namespaces of a catalog and the tables and volumes in them. A namespace's contents are
 * read from the catalog server when it is first opened, so a large catalog costs nothing until
 * explored; the filter searches what was read.
 */
export function CatalogTree({ projectSlug, catalog }: { projectSlug: string; catalog: string }) {
  const navigate = useNavigate()
  const top = useQuery(namespacesQuery(projectSlug, catalog, []))
  // Every volume of the catalog in one request, shared by its namespaces. Volumes live in
  // single-level namespaces only.
  const volumes = useQuery(volumesQuery(projectSlug, catalog))
  const [filter, setFilter] = useState('')
  // Until the reader opens or closes one, a small catalog starts with its namespaces open.
  const [chosen, setChosen] = useState<{ expanded: Set<string>; read: Set<string> }>()
  const initial = new Set(top.data && top.data.length <= OPEN_UP_TO ? top.data.map(namespaceId) : [])
  const expanded = chosen?.expanded ?? initial
  // Every namespace opened so far stays read, so the filter finds what is in it after it closes.
  const read = [...(chosen?.read ?? initial)].map(parseNamespace)

  const children = useQueries({ queries: read.map((namespace) => namespacesQuery(projectSlug, catalog, namespace)) })
  const tables = useQueries({ queries: read.map((namespace) => tablesQuery(projectSlug, catalog, namespace)) })
  const readAt = new Map(read.map((namespace, index) => [namespaceId(namespace), index]))

  function namespaceItem(namespace: string[]): TreeItem {
    const id = namespaceId(namespace)
    const item: TreeItem = {
      id,
      label: namespace.at(-1) ?? '',
      icon: 'folder',
      openIcon: 'folder-open',
      branch: true,
      emptyLabel: 'No tables or volumes',
    }
    const index = readAt.get(id)
    if (index === undefined) {
      return item
    }
    const parts = [children[index], tables[index], volumes]
    const failed = parts.find((part) => part.isError)
    let status: TreeStatus | undefined
    if (failed) {
      status = { error: failed.error, retry: () => parts.filter((part) => part.isError).forEach((part) => void part.refetch()) }
    } else if (parts.some((part) => part.isPending)) {
      status = 'loading'
    }
    if (status) {
      return { ...item, status }
    }
    const name = [catalog, ...namespace].join('.')
    return {
      ...item,
      children: [
        ...(children[index].data ?? []).map(namespaceItem),
        ...(tables[index].data ?? []).map((table) => tableItem(namespace, table)),
        ...(volumes.data ?? []).filter((volume) => volume.namespace === name.slice(catalog.length + 1)).map(volumeItem),
      ],
    }
  }

  function tableItem(namespace: string[], table: string): TreeItem {
    const name = [catalog, ...namespace, table].join('.')
    return {
      id: tableId(namespace, table),
      label: table,
      icon: 'table',
      actions: (
        <MenuItem onClick={() => copyPath(name, 'Name')}>
          <Icon name="copy" />
          Copy name
        </MenuItem>
      ),
    }
  }

  function volumeItem(volume: Volume): TreeItem {
    return {
      id: `v:${volume.id}`,
      label: volume.name,
      icon: 'volume',
      actions: (
        <MenuItem onClick={() => copyPath(volume.path)}>
          <Icon name="copy" />
          Copy path
        </MenuItem>
      ),
    }
  }

  function onActivate(item: TreeItem) {
    if (item.id.startsWith('t:')) {
      const path = JSON.parse(item.id.slice(2)) as string[]
      void navigate({
        to: '/p/$project/catalogs/$catalog/tables/$',
        params: { project: projectSlug, catalog, _splat: path.join('/') },
      })
    } else if (item.id.startsWith('v:')) {
      const volume = volumes.data?.find((each) => `v:${each.id}` === item.id)
      if (volume) {
        void navigate({
          to: '/p/$project/catalogs/$catalog/volumes/$namespace/$volume',
          params: { project: projectSlug, catalog, namespace: volume.namespace, volume: volume.name },
        })
      }
    }
  }

  const status: TreeStatus | undefined = top.isError
    ? { error: top.error, retry: () => void top.refetch() }
    : top.isPending
      ? 'loading'
      : undefined

  return (
    <div className="flex flex-col gap-2">
      {top.data && top.data.length > 0 && (
        <FilterInput label="Filter tables and volumes" value={filter} onChange={setFilter} className="max-w-80" />
      )}
      <Tree
        label={`Catalog ${catalog}`}
        items={(top.data ?? []).map(namespaceItem)}
        expanded={expanded}
        onExpandedChange={(next) =>
          setChosen({
            expanded: next,
            read: new Set([...(chosen?.read ?? initial), ...next].filter((id) => id.startsWith('n:'))),
          })
        }
        onActivate={onActivate}
        filter={filter}
        status={status}
        empty={
          <EmptyState title="No namespaces">
            An ingestion creates its namespace on its first run, and a new volume its own;{' '}
            <code>CREATE NAMESPACE</code> in a query does too.
          </EmptyState>
        }
      />
    </div>
  )
}
