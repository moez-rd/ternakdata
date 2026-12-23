import { useQueries, useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useRef, useState } from 'react'
import type { Catalog } from '@/api/client'
import { Icon } from '@/components/Icon'
import { FilterInput } from '@/components/ui/FilterInput'
import { MenuItem } from '@/components/ui/Menu'
import { Tree, type TreeButton, type TreeItem, type TreeStatus } from '@/components/ui/Tree'
import { catalogsQuery, namespacesQuery, tableQuery, tablesQuery } from '@/features/catalogs/api'
import { NoCatalogs } from '@/features/catalogs/NoCatalogs'
import { copyPath } from '@/features/catalogs/copyPath'
import { sqlName, tableLink } from '@/features/catalogs/paths'
import { shortName, type CatalogName } from '@/features/workspaces/editors/insertName'
import { missingPlace, useNameTarget, useNameTargetState } from '@/features/workspaces/editors/nameTarget'

// Tree ids: the kind, then the object's path from its catalog.
const catalogId = (catalog: string) => `c:${JSON.stringify([catalog])}`
const namespaceId = (path: string[]) => `n:${JSON.stringify(path)}`
const tableId = (path: string[]) => `t:${JSON.stringify(path)}`
const columnId = (path: string[]) => `f:${JSON.stringify(path)}`
const pathOf = (id: string) => JSON.parse(id.slice(2)) as string[]

/** The name a row stands for; a catalog or a namespace has none to insert. */
function nameOf(id: string): CatalogName | null {
  const path = pathOf(id)
  if (id.startsWith('t:')) {
    return { kind: 'table', path }
  }
  return id.startsWith('f:') ? { kind: 'column', name: path.at(-1) ?? '' } : null
}

// On a phone the panel is most of the page, and the focus in the editor would bring up the keyboard.
const isNarrow = () => matchMedia('(max-width: 767px)').matches

const INSERT_KEYS = /Mac|iPhone|iPad/.test(navigator.userAgent) ? '⌘Enter' : 'Ctrl+Enter'

interface Props {
  project: string
  /** Puts a query of a table in the editor, from its ⋯. Leave out where the editor holds more. */
  onQuery?: (sql: string) => void
}

/**
 * The catalog beside an editor: the catalogs, namespaces and tables that the caller may read, and
 * each table's columns with their types. Each level is read when it first opens, as in the catalog
 * explorer. A table's or a column's >> puts its name in the page's `NameTarget`.
 */
export function InsertCatalogTree(props: Props) {
  const { data, error, isError, refetch } = useQuery(catalogsQuery(props.project))
  if (!data) {
    return (
      <Tree
        label="Catalog"
        items={[]}
        expanded={new Set()}
        onExpandedChange={() => {}}
        status={isError ? { error, retry: () => void refetch() } : 'loading'}
      />
    )
  }
  return <LoadedTree {...props} catalogs={data} />
}

function LoadedTree({ project, onQuery, catalogs }: Props & { catalogs: Catalog[] }) {
  const target = useNameTarget()
  const { place, notebook } = useNameTargetState()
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

  // An insert from a menu moves the focus once the menu, which holds it, has closed.
  const focusEditor = useRef(false)

  function insertFromMenu(name: CatalogName) {
    target.insert(name, { focus: false })
    focusEditor.current = !isNarrow()
  }

  function insertButton(name: CatalogName): TreeButton {
    return {
      icon: 'insert',
      label: place ? `Insert ${shortName(name)} (${INSERT_KEYS})` : missingPlace({ notebook }),
      disabled: !place,
      onClick: () => target.insert(name, { focus: !isNarrow() }),
    }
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
      button: insertButton({ kind: 'table', path }),
      actions: (
        <>
          <MenuItem onClick={() => insertFromMenu({ kind: 'table', path })}>
            <Icon name="insert" />
            Insert name
          </MenuItem>
          {onQuery && (
            <MenuItem onClick={() => onQuery(`SELECT * FROM ${name} LIMIT 100`)}>
              <Icon name="query" />
              Query
            </MenuItem>
          )}
          <MenuItem onClick={() => copyPath(path.join('.'), 'Name')}>
            <Icon name="copy" />
            Copy name
          </MenuItem>
          <MenuItem render={<Link {...tableLink(project, catalog, rest.slice(0, -1), rest.at(-1) ?? '')} />}>
            <Icon name="catalog" />
            Open in Catalog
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
        id: columnId([...path, column.name]),
        label: column.name,
        trailing: column.type,
        button: insertButton({ kind: 'column', name: column.name }),
      })),
    }
  }

  return (
    <div className="flex flex-col gap-2">
      {catalogs.length > 0 && <FilterInput label="Filter tables and columns" value={filter} onChange={setFilter} />}
      <Tree
        label="Catalog"
        items={catalogs.map(catalogItem)}
        expanded={state.expanded}
        onExpandedChange={(next) =>
          setState({
            expanded: next,
            read: new Set([...state.read, ...[...next].filter((id) => !id.startsWith('f:'))]),
          })
        }
        menuFinalFocus={() => {
          const editor = focusEditor.current ? target.element() : null
          focusEditor.current = false
          return editor
        }}
        onItemKeyDown={(event, item) => {
          if (event.key !== 'Enter' || !(event.ctrlKey || event.metaKey)) {
            return
          }
          event.preventDefault()
          const name = nameOf(item.id)
          if (name) {
            // The focus stays, for the next column.
            target.insert(name, { focus: false })
          }
        }}
        filter={filter}
        empty={<NoCatalogs project={project} />}
      />
    </div>
  )
}
