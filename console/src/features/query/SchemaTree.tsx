import { useQueries, useSuspenseQuery } from '@tanstack/react-query'
import { useState } from 'react'
import type { Catalog } from '@/api/client'
import { Icon } from '@/components/Icon'
import { FilterInput } from '@/components/ui/FilterInput'
import { MenuItem } from '@/components/ui/Menu'
import { Tree, type TreeItem, type TreeStatus } from '@/components/ui/Tree'
import { catalogsQuery, namespacesQuery, tableQuery, tablesQuery } from '@/features/catalogs/api'
import { NoCatalogs } from '@/features/catalogs/NoCatalogs'
import { copyPath } from '@/features/catalogs/copyPath'
import { sqlName } from '@/features/catalogs/paths'

// Tree ids: the kind, then the object's path from its catalog.
const catalogId = (catalog: string) => `c:${JSON.stringify([catalog])}`
const namespaceId = (path: string[]) => `n:${JSON.stringify(path)}`
const tableId = (path: string[]) => `t:${JSON.stringify(path)}`
const pathOf = (id: string) => JSON.parse(id.slice(2)) as string[]

/**
 * The SQL editor's schema panel: the catalogs, namespaces and tables that the caller may read, and each
 * table's columns with their types. Each level is read when it first opens, as in the catalog
 * explorer. A table's ⋯ puts a query of it in the editor, through `onQuery`.
 */
export function SchemaTree({ project, onQuery }: { project: string; onQuery: (sql: string) => void }) {
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(project))
  const [filter, setFilter] = useState('')
  // A project with a single catalog starts with it open.
  const [state, setState] = useState(() => {
    const open = catalogs.length === 1 ? [catalogId(catalogs[0].sql_name)] : []
    return { expanded: new Set(open), read: new Set(open) }
  })

  // Everything opened so far stays read, so the filter finds what is in it.
  const read = [...state.read]
  const readCatalogs = read.filter((id) => id.startsWith('c:')).map((id) => pathOf(id)[0])
  const readNamespaces = read.filter((id) => id.startsWith('n:')).map(pathOf)
  const readTables = read.filter((id) => id.startsWith('t:')).map(pathOf)

  const tops = useQueries({ queries: readCatalogs.map((catalog) => namespacesQuery(project, catalog, [])) })
  const children = useQueries({
    queries: readNamespaces.map(([catalog, ...namespace]) => namespacesQuery(project, catalog, namespace)),
  })
  const tables = useQueries({
    queries: readNamespaces.map(([catalog, ...namespace]) => tablesQuery(project, catalog, namespace)),
  })
  const details = useQueries({
    queries: readTables.map(([catalog, ...rest]) => tableQuery(project, catalog, rest.slice(0, -1), rest.at(-1) ?? '')),
  })
  const catalogAt = new Map(readCatalogs.map((catalog, index) => [catalog, index]))
  const namespaceAt = new Map(readNamespaces.map((path, index) => [JSON.stringify(path), index]))
  const tableAt = new Map(readTables.map((path, index) => [JSON.stringify(path), index]))

  type Part = (typeof tops)[number] | (typeof tables)[number] | (typeof details)[number]
  function statusOf(parts: Part[]): TreeStatus | undefined {
    const failed = parts.find((part) => part.isError)
    if (failed) {
      return {
        error: failed.error,
        retry: () => parts.filter((part) => part.isError).forEach((part) => void part.refetch()),
      }
    }
    return parts.some((part) => part.isPending) ? 'loading' : undefined
  }

  function catalogItem(catalog: Catalog): TreeItem {
    const name = catalog.sql_name
    if (catalog.status !== 'active') {
      return { id: catalogId(name), label: name, icon: 'database', trailing: catalog.status }
    }
    const item: TreeItem = { id: catalogId(name), label: name, icon: 'database', branch: true, emptyLabel: 'No namespaces' }
    const index = catalogAt.get(name)
    if (index === undefined) {
      return item
    }
    const status = statusOf([tops[index]])
    return status
      ? { ...item, status }
      : { ...item, children: (tops[index].data ?? []).map((namespace) => namespaceItem([name, ...namespace])) }
  }

  function namespaceItem(path: string[]): TreeItem {
    const item: TreeItem = {
      id: namespaceId(path),
      label: path.at(-1) ?? '',
      icon: 'folder',
      openIcon: 'folder-open',
      branch: true,
      emptyLabel: 'No tables',
    }
    const index = namespaceAt.get(JSON.stringify(path))
    if (index === undefined) {
      return item
    }
    const status = statusOf([children[index], tables[index]])
    if (status) {
      return { ...item, status }
    }
    return {
      ...item,
      children: [
        ...(children[index].data ?? []).map((child) => namespaceItem([path[0], ...child])),
        ...(tables[index].data ?? []).map((table) => tableItem([...path, table])),
      ],
    }
  }

  function tableItem(path: string[]): TreeItem {
    const [catalog, ...rest] = path
    const name = sqlName(catalog, rest.slice(0, -1), rest.at(-1) ?? '')
    const item: TreeItem = {
      id: tableId(path),
      label: path.at(-1) ?? '',
      icon: 'table',
      branch: true,
      emptyLabel: 'No columns',
      actions: (
        <>
          <MenuItem onClick={() => onQuery(`SELECT * FROM ${name} LIMIT 100`)}>
            <Icon name="query" />
            Query
          </MenuItem>
          <MenuItem onClick={() => copyPath(path.join('.'), 'Name')}>
            <Icon name="copy" />
            Copy name
          </MenuItem>
        </>
      ),
    }
    const index = tableAt.get(JSON.stringify(path))
    if (index === undefined) {
      return item
    }
    const status = statusOf([details[index]])
    if (status) {
      return { ...item, status }
    }
    return {
      ...item,
      children: (details[index].data?.columns ?? []).map((column) => ({
        id: `col:${JSON.stringify([...path, column.name])}`,
        label: column.name,
        trailing: column.type,
      })),
    }
  }

  return (
    <div className="flex flex-col gap-2">
      {catalogs.length > 0 && <FilterInput label="Filter tables and columns" value={filter} onChange={setFilter} />}
      <Tree
        label="Schema"
        items={catalogs.map(catalogItem)}
        expanded={state.expanded}
        onExpandedChange={(next) =>
          setState({
            expanded: next,
            read: new Set([...state.read, ...[...next].filter((id) => !id.startsWith('col:'))]),
          })
        }
        filter={filter}
        empty={<NoCatalogs project={project} />}
      />
    </div>
  )
}
