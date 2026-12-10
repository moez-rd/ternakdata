import { useMutation } from '@tanstack/react-query'
import { api, unwrap, type QueryRun } from '@/api/client'

/**
 * Runs SQL on the project's catalogs. A mutation, not a query: it runs when the user
 * asks, and each run may give a different answer, so nothing is cached.
 */
export function useRunQuery(project: string) {
  return useMutation({
    mutationFn: (body: QueryRun) =>
      unwrap(
        api.POST('/api/v1/projects/{project_slug}/query', {
          params: { path: { project_slug: project } },
          body,
        }),
      ),
  })
}
