import { queryOptions, useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { api, unwrap, type Project, type ProjectCreate } from '@/api/client'

export const projectsQuery = () =>
  queryOptions({
    queryKey: ['projects'],
    queryFn: () => unwrap(api.GET('/api/v1/projects')),
  })

export const projectQuery = (slug: string) =>
  queryOptions({
    queryKey: ['projects', slug],
    queryFn: () => unwrap(api.GET('/api/v1/projects/{slug}', { params: { path: { slug } } })),
  })

/** Puts the project the API returned into the cache and refreshes the list. */
function saved(queryClient: QueryClient, project: Project) {
  queryClient.setQueryData(projectQuery(project.slug).queryKey, project)
  return queryClient.invalidateQueries({ queryKey: projectsQuery().queryKey, exact: true })
}

export function useCreateProject() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ProjectCreate) => unwrap(api.POST('/api/v1/projects', { body })),
    onSuccess: (project) => saved(queryClient, project),
  })
}

export function useRenameProject(slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (displayName: string) =>
      unwrap(
        api.PATCH('/api/v1/projects/{slug}', {
          params: { path: { slug } },
          body: { display_name: displayName },
        }),
      ),
    onSuccess: (project) => saved(queryClient, project),
  })
}

export function useRetryProject(slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () =>
      unwrap(api.POST('/api/v1/projects/{slug}/retry', { params: { path: { slug } } })),
    onSuccess: (project) => saved(queryClient, project),
  })
}

export function useDeleteProject(slug: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (confirmSlug: string) =>
      unwrap(
        api.DELETE('/api/v1/projects/{slug}', {
          params: { path: { slug }, query: { confirm_slug: confirmSlug } },
        }),
      ),
    onSuccess: () => {
      // The project's own cache entry is left for garbage collection: removing it now
      // would make the still-mounted project page fetch it again and get a 404.
      queryClient.setQueryData(projectsQuery().queryKey, (projects) =>
        projects?.filter((project) => project.slug !== slug),
      )
      return queryClient.invalidateQueries({ queryKey: projectsQuery().queryKey, exact: true })
    },
  })
}
