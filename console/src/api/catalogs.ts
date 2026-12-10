import { queryOptions, useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { api, unwrap, type Catalog, type CatalogCreate } from '@/api/client'

// Keys sit under the project's own key, ['projects', project], so they read as its children.
export const catalogsQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'catalogs'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/catalogs', {
          params: { path: { project_slug: project } },
        }),
      ),
  })

export const catalogQuery = (project: string, slug: string) =>
  queryOptions({
    queryKey: ['projects', project, 'catalogs', slug],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/catalogs/{slug}', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
  })

/** Puts the catalog the API returned into the cache and refreshes the project's list. */
function saved(queryClient: QueryClient, project: string, catalog: Catalog) {
  queryClient.setQueryData(catalogQuery(project, catalog.slug).queryKey, catalog)
  return queryClient.invalidateQueries({ queryKey: catalogsQuery(project).queryKey, exact: true })
}

export function useCreateCatalog(project: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: CatalogCreate) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/catalogs', {
          params: { path: { project_slug: project } },
          body,
        }),
      ),
    onSuccess: (catalog) => saved(queryClient, project, catalog),
  })
}

export function useRenameCatalog(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (displayName: string) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_slug}/catalogs/{slug}', {
          params: { path: { project_slug: project, slug } },
          body: { display_name: displayName },
        }),
      ),
    onSuccess: (catalog) => saved(queryClient, project, catalog),
  })
}

export function useRetryCatalog(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/catalogs/{slug}/retry', {
          params: { path: { project_slug: project, slug } },
        }),
      ),
    onSuccess: (catalog) => saved(queryClient, project, catalog),
  })
}

export function useDeleteCatalog(project: string, slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (confirmSlug: string) =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_slug}/catalogs/{slug}', {
          params: { path: { project_slug: project, slug }, query: { confirm_slug: confirmSlug } },
        }),
      ),
    onSuccess: () => {
      // As with projects: the catalog's own entry is left for garbage collection, so the
      // still-mounted catalog page does not fetch it again and get a 404.
      queryClient.setQueryData(catalogsQuery(project).queryKey, (catalogs) =>
        catalogs?.filter((catalog) => catalog.slug !== slug),
      )
      return queryClient.invalidateQueries({
        queryKey: catalogsQuery(project).queryKey,
        exact: true,
      })
    },
  })
}

// What a catalog holds lives on the catalog server, so it is read when shown, not kept long.
// A namespace is a list of levels: ['sales', 'bronze'] is sales.bronze in SQL.

export const namespacesQuery = (project: string, catalog: string, parent: string[]) =>
  queryOptions({
    queryKey: ['projects', project, 'catalogs', catalog, 'namespaces', parent],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/catalogs/{slug}/namespaces', {
          params: { path: { project_slug: project, slug: catalog }, query: { parent } },
        }),
      ),
  })

export const tablesQuery = (project: string, catalog: string, namespace: string[]) =>
  queryOptions({
    queryKey: ['projects', project, 'catalogs', catalog, 'tables', namespace],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/catalogs/{slug}/tables', {
          params: { path: { project_slug: project, slug: catalog }, query: { namespace } },
        }),
      ),
  })

export const tableQuery = (project: string, catalog: string, namespace: string[], table: string) =>
  queryOptions({
    queryKey: ['projects', project, 'catalogs', catalog, 'tables', namespace, table],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/catalogs/{slug}/tables/{table}', {
          params: {
            path: { project_slug: project, slug: catalog, table },
            query: { namespace },
          },
        }),
      ),
  })
