import { useQueries, useSuspenseQuery } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import { useRef, useState } from 'react'
import type { Catalog, Volume } from '@/api/client'
import { Icon } from '@/components/Icon'
import { FilterInput } from '@/components/ui/FilterInput'
import { MenuItem, MenuSeparator } from '@/components/ui/Menu'
import { Tree, type TreeItem, type TreeStatus } from '@/components/ui/Tree'
import { mayWriteNamespace } from '@/features/catalogs/access'
import { catalogsQuery, namespacesQuery, tablesQuery, volumesQuery } from '@/features/catalogs/api'
import { NoCatalogs } from '@/features/catalogs/NoCatalogs'
import { copyPath } from '@/features/catalogs/copyPath'
import {
  CreateNamespaceDialog,
  CreateVolumeDialog,
  DeleteCatalogDialog,
  DeleteNamespaceDialog,
  DeleteVolumeDialog,
} from '@/features/catalogs/dialogs'
import { catalogLink, namespaceLink, sqlName, tableLink, volumeLink } from '@/features/catalogs/paths'
import { useCanManageProject } from '@/features/projects/api'
import { saveSql } from '@/features/query/savedSql'

/** What the explorer shows, from its URL; nothing on the explorer's own page. */
export interface Selection {
  catalog: string
  namespace?: string[]
  table?: string
  volume?: string
}

// Tree ids: the kind, then the object's path from its catalog. A volume's namespace is one level.
const catalogId = (catalog: string) => `c:${JSON.stringify([catalog])}`
const namespaceId = (catalog: string, namespace: string[]) => `n:${JSON.stringify([catalog, ...namespace])}`
const tableId = (catalog: string, namespace: string[], table: string) =>
  `t:${JSON.stringify([catalog, ...namespace, table])}`
const volumeId = (catalog: string, namespace: string, volume: string) =>
  `v:${JSON.stringify([catalog, namespace, volume])}`
const pathOf = (id: string) => JSON.parse(id.slice(2)) as string[]

function selectedId(selection: Selection | undefined): string | undefined {
  if (!selection) {
    return undefined
  }
  const { catalog, namespace, table, volume } = selection
  if (namespace && table) {
    return tableId(catalog, namespace, table)
  }
  if (namespace && volume) {
    return volumeId(catalog, namespace[0], volume)
  }
  return namespace ? namespaceId(catalog, namespace) : catalogId(catalog)
}

/** The catalog and namespaces that hold the selection, which open to show it. */
function ancestors(selection: Selection | undefined): string[] {
  if (!selection) {
    return []
  }
  const { catalog, namespace = [], table, volume } = selection
  const levels = table || volume ? namespace.length : namespace.length - 1
  return [
    catalogId(catalog),
    ...Array.from({ length: Math.max(levels, 0) }, (_, depth) =>
      namespaceId(catalog, namespace.slice(0, depth + 1)),
    ),
  ]
}

/** Whether the object at `path` is the selection or holds it. */
function holds(path: string[], selection: Selection | undefined): boolean {
  if (!selection) {
    return false
  }
  const selected = [selection.catalog, ...(selection.namespace ?? []), selection.table ?? selection.volume ?? '']
  return path.every((level, index) => selected[index] === level)
}

type Dialog =
  | { kind: 'create-namespace'; catalog: string }
  | { kind: 'create-volume'; catalog: string; namespace: string }
  | { kind: 'delete-catalog'; catalog: string }
  | { kind: 'delete-namespace'; catalog: string; namespace: string[] }
  | { kind: 'delete-volume'; catalog: string; namespace: string; volume: string }

/**
 * The project's catalogs, their namespaces and the tables and volumes in them. What a catalog
 * or namespace holds is read when it first opens, so a large catalog costs nothing until
 * explored; the filter searches what was read. The selection comes from the URL, and the
 * branches holding it open.
 */
export function CatalogTree({ project, selection }: { project: string; selection: Selection | undefined }) {
  const navigate = useNavigate()
  const { data: catalogs } = useSuspenseQuery(catalogsQuery(project))
  const canManage = useCanManageProject(project)
  const [filter, setFilter] = useState('')
  const [dialog, setDialog] = useState<Dialog>()
  const container = useRef<HTMLDivElement>(null)

  const selected = selectedId(selection)
  const [state, setState] = useState(() => {
    // A project with a single catalog starts with it open.
    const open = selection ? ancestors(selection) : catalogs.length === 1 ? [catalogId(catalogs[0].sql_name)] : []
    return { expanded: new Set(open), read: new Set(open), revealed: selected }
  })
  // A new selection, from a link or the address bar, opens the branches that hold it.
  if (state.revealed !== selected) {
    const open = ancestors(selection)
    setState({
      expanded: new Set([...state.expanded, ...open]),
      read: new Set([...state.read, ...open]),
      revealed: selected,
    })
  }

  // Every catalog and namespace opened so far stays read, so the filter finds what is in it.
  const read = [...state.read].map((id) => ({ id, path: pathOf(id) }))
  const readCatalogs = read.filter(({ id }) => id.startsWith('c:')).map(({ path }) => path[0])
  const readNamespaces = read.filter(({ id }) => id.startsWith('n:')).map(({ path }) => path)

  const tops = useQueries({ queries: readCatalogs.map((catalog) => namespacesQuery(project, catalog, [])) })
  // Every volume of a catalog in one request, shared by its namespaces.
  const volumes = useQueries({ queries: readCatalogs.map((catalog) => volumesQuery(project, catalog)) })
  const children = useQueries({
    queries: readNamespaces.map(([catalog, ...namespace]) => namespacesQuery(project, catalog, namespace)),
  })
  const tables = useQueries({
    queries: readNamespaces.map(([catalog, ...namespace]) => tablesQuery(project, catalog, namespace)),
  })
  const catalogAt = new Map(readCatalogs.map((catalog, index) => [catalog, index]))
  const namespaceAt = new Map(readNamespaces.map((path, index) => [JSON.stringify(path), index]))

  type Part = (typeof tops)[number] | (typeof children)[number] | (typeof tables)[number] | (typeof volumes)[number]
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
    const remove = canManage && (
      <MenuItem className="text-danger data-[highlighted]:text-danger" onClick={() => setDialog({ kind: 'delete-catalog', catalog: name })}>
        <Icon name="delete" />
        Delete catalog
      </MenuItem>
    )
    if (catalog.status !== 'active') {
      // Its contents live on the catalog server, which has none of it yet.
      return { id: catalogId(name), label: name, icon: 'database', trailing: catalog.status, actions: remove || undefined }
    }
    const item: TreeItem = {
      id: catalogId(name),
      label: name,
      icon: 'database',
      branch: true,
      emptyLabel: 'No namespaces',
      // Who may delete it may write it.
      actions: catalog.may_write ? (
        <>
          <MenuItem onClick={() => setDialog({ kind: 'create-namespace', catalog: name })}>
            <Icon name="plus" />
            Create namespace
          </MenuItem>
          {remove && <MenuSeparator />}
          {remove}
        </>
      ) : undefined,
    }
    const index = catalogAt.get(name)
    if (index === undefined) {
      return item
    }
    const status = statusOf([tops[index]])
    return status
      ? { ...item, status }
      : { ...item, children: (tops[index].data ?? []).map((namespace) => namespaceItem(catalog, namespace)) }
  }

  function namespaceItem(holder: Catalog, namespace: string[]): TreeItem {
    const catalog = holder.sql_name
    // Volumes live in namespaces of one level.
    const mayCreate = namespace.length === 1 && mayWriteNamespace(holder, namespace)
    const mayDelete = mayWriteNamespace(holder, namespace.slice(0, -1))
    const item: TreeItem = {
      id: namespaceId(catalog, namespace),
      label: namespace.at(-1) ?? '',
      icon: 'folder',
      openIcon: 'folder-open',
      branch: true,
      emptyLabel: 'No tables or volumes',
      actions: mayCreate || mayDelete ? (
        <>
          {mayCreate && (
            <MenuItem onClick={() => setDialog({ kind: 'create-volume', catalog, namespace: namespace[0] })}>
              <Icon name="plus" />
              Create volume
            </MenuItem>
          )}
          {mayCreate && mayDelete && <MenuSeparator />}
          {mayDelete && (
            <MenuItem
              className="text-danger data-[highlighted]:text-danger"
              onClick={() => setDialog({ kind: 'delete-namespace', catalog, namespace })}
            >
              <Icon name="delete" />
              Delete namespace
            </MenuItem>
          )}
        </>
      ) : undefined,
    }
    const index = namespaceAt.get(JSON.stringify([catalog, ...namespace]))
    const catalogIndex = catalogAt.get(catalog)
    if (index === undefined || catalogIndex === undefined) {
      return item
    }
    const status = statusOf([children[index], tables[index], volumes[catalogIndex]])
    if (status) {
      return { ...item, status }
    }
    const own = namespace.length === 1 ? (volumes[catalogIndex].data ?? []).filter((v) => v.namespace === namespace[0]) : []
    return {
      ...item,
      children: [
        ...(children[index].data ?? []).map((child) => namespaceItem(holder, child)),
        ...(tables[index].data ?? []).map((table) => tableItem(catalog, namespace, table)),
        ...own.map((volume) => volumeItem(catalog, volume)),
      ],
    }
  }

  function tableItem(catalog: string, namespace: string[], table: string): TreeItem {
    return {
      id: tableId(catalog, namespace, table),
      label: table,
      icon: 'table',
      actions: (
        <>
          <MenuItem onClick={() => query(catalog, namespace, table)}>
            <Icon name="query" />
            Query
          </MenuItem>
          <MenuItem onClick={() => copyPath([catalog, ...namespace, table].join('.'), 'Name')}>
            <Icon name="copy" />
            Copy name
          </MenuItem>
        </>
      ),
    }
  }

  function volumeItem(catalog: string, volume: Volume): TreeItem {
    return {
      id: volumeId(catalog, volume.namespace, volume.name),
      label: volume.name,
      icon: 'volume',
      actions: (
        <>
          <MenuItem onClick={() => copyPath(volume.path)}>
            <Icon name="copy" />
            Copy path
          </MenuItem>
          {canManage && (
            <MenuItem
              onClick={() =>
                void navigate({
                  to: '/p/$project/ingestions/new',
                  params: { project },
                  search: { volume: `${catalog}.${volume.namespace}.${volume.name}` },
                })
              }
            >
              <Icon name="ingestions" />
              Load into table
            </MenuItem>
          )}
          {volume.may_manage && (
            <>
              <MenuSeparator />
              <MenuItem
                className="text-danger data-[highlighted]:text-danger"
                onClick={() =>
                  setDialog({ kind: 'delete-volume', catalog, namespace: volume.namespace, volume: volume.name })
                }
              >
                <Icon name="delete" />
                Delete volume
              </MenuItem>
            </>
          )}
        </>
      ),
    }
  }

  function query(catalog: string, namespace: string[], table: string) {
    // Replaces what the SQL editor held: the item says what it does.
    saveSql(project, `SELECT * FROM ${sqlName(catalog, namespace, table)} LIMIT 100`)
    void navigate({ to: '/p/$project/sql', params: { project } })
  }

  function onActivate(item: TreeItem) {
    const [catalog, ...rest] = pathOf(item.id)
    const link =
      item.id.startsWith('c:')
        ? catalogLink(project, catalog)
        : item.id.startsWith('n:')
          ? namespaceLink(project, catalog, rest)
          : item.id.startsWith('t:')
            ? tableLink(project, catalog, rest.slice(0, -1), rest.at(-1) ?? '')
            : volumeLink(project, catalog, rest[0], rest[1])
    void navigate(link)
  }

  /** After a delete: leaves for `parent` when the page shows the deleted object or what it held. */
  function leave(path: string[], toParent: () => void) {
    if (holds(path, selection)) {
      toParent()
    }
  }

  // Focus goes back to the row whose menu opened the dialog: the tree's focusable row.
  const finalFocus = () =>
    container.current?.querySelector<HTMLElement>('[role="treeitem"][tabindex="0"]') ?? true
  const dialogProps = {
    open: true,
    onOpenChange: (open: boolean) => !open && setDialog(undefined),
    finalFocus,
  }

  return (
    <div ref={container} className="flex flex-col gap-2">
      {catalogs.length > 0 && (
        <FilterInput label="Filter catalogs, tables and volumes" value={filter} onChange={setFilter} />
      )}
      <Tree
        label="Catalogs"
        items={catalogs.map(catalogItem)}
        expanded={state.expanded}
        onExpandedChange={(next) =>
          setState({
            ...state,
            expanded: next,
            read: new Set([...state.read, ...[...next].filter((id) => id.startsWith('c:') || id.startsWith('n:'))]),
          })
        }
        selected={selected}
        onActivate={onActivate}
        filter={filter}
        empty={<NoCatalogs project={project} />}
      />
      {dialog?.kind === 'create-namespace' && (
        <CreateNamespaceDialog project={project} catalog={dialog.catalog} {...dialogProps} />
      )}
      {dialog?.kind === 'create-volume' && (
        <CreateVolumeDialog project={project} catalog={dialog.catalog} namespace={dialog.namespace} {...dialogProps} />
      )}
      {dialog?.kind === 'delete-catalog' && (
        <DeleteCatalogDialog
          project={project}
          catalog={dialog.catalog}
          onDeleted={() => leave([dialog.catalog], () => void navigate({ to: '/p/$project/catalog', params: { project } }))}
          {...dialogProps}
        />
      )}
      {dialog?.kind === 'delete-namespace' && (
        <DeleteNamespaceDialog
          project={project}
          catalog={dialog.catalog}
          namespace={dialog.namespace}
          onDeleted={() =>
            leave(
              [dialog.catalog, ...dialog.namespace],
              () =>
                void navigate(
                  dialog.namespace.length === 1
                    ? catalogLink(project, dialog.catalog)
                    : namespaceLink(project, dialog.catalog, dialog.namespace.slice(0, -1)),
                ),
            )
          }
          {...dialogProps}
        />
      )}
      {dialog?.kind === 'delete-volume' && (
        <DeleteVolumeDialog
          volume={{ project, catalog: dialog.catalog, namespace: dialog.namespace, volume: dialog.volume }}
          onDeleted={() =>
            leave(
              [dialog.catalog, dialog.namespace, dialog.volume],
              () => void navigate(namespaceLink(project, dialog.catalog, [dialog.namespace])),
            )
          }
          {...dialogProps}
        />
      )}
    </div>
  )
}
