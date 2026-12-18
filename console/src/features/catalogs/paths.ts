import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'

// Where each object of a catalog lives in the catalog explorer's URL. A namespace's levels are
// joined with dots, as in SQL: an identifier never holds a dot. A fixed word sits before each
// kind of object, so no name can be mistaken for a tab: a namespace may be called "settings".
//
//   /p/sales/catalog/main                                    the catalog (Overview, settings)
//   /p/sales/catalog/main/namespaces/raw.shop                a namespace
//   /p/sales/catalog/main/namespaces/raw.shop/tables/orders  a table (Columns, sample, details)
//   /p/sales/catalog/main/namespaces/landing/volumes/files   a volume

export const toNamespaceParam = (namespace: string[]) => namespace.join('.')
export const fromNamespaceParam = (param: string) => param.split('.')

export const catalogLink = (project: string, catalog: string) =>
  ({ to: '/p/$project/catalog/$catalog', params: { project, catalog } }) as const

export const namespaceLink = (project: string, catalog: string, namespace: string[]) =>
  ({
    to: '/p/$project/catalog/$catalog/namespaces/$namespace',
    params: { project, catalog, namespace: toNamespaceParam(namespace) },
  }) as const

export const tableLink = (project: string, catalog: string, namespace: string[], table: string) =>
  ({
    to: '/p/$project/catalog/$catalog/namespaces/$namespace/tables/$table',
    params: { project, catalog, namespace: toNamespaceParam(namespace), table },
  }) as const

export const volumeLink = (project: string, catalog: string, namespace: string, volume: string) =>
  ({
    to: '/p/$project/catalog/$catalog/namespaces/$namespace/volumes/$volume',
    params: { project, catalog, namespace, volume },
  }) as const

/** An identifier as Spark SQL takes it: in backticks unless it is a plain word. */
export function quoteIdentifier(identifier: string): string {
  return /^[A-Za-z_][A-Za-z0-9_]*$/.test(identifier)
    ? identifier
    : `\`${identifier.replaceAll('`', '``')}\``
}

/** The table's name in SQL: catalog.namespace.table, each part quoted when it needs to be. */
export function sqlName(catalog: string, namespace: string[], table: string): string {
  return [catalog, ...namespace, table].map(quoteIdentifier).join('.')
}

/**
 * The breadcrumb of an object at `path` (catalog, then namespace levels, then maybe a table or
 * volume): the explorer, then each catalog and namespace that holds it, the object last.
 */
export function breadcrumb(project: string, path: string[]): BreadcrumbItem[] {
  const [catalog, ...rest] = path
  return [
    { label: 'Catalog', to: '/p/$project/catalog', params: { project } },
    ...path.map((label, index): BreadcrumbItem => {
      if (index === path.length - 1) {
        return { label }
      }
      return index === 0
        ? { label, ...catalogLink(project, catalog) }
        : { label, ...namespaceLink(project, catalog, rest.slice(0, index)) }
    }),
  ]
}
