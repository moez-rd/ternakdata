import { queryOptions, useMutation, useQueryClient } from '@tanstack/react-query'
import { api, type GrantGive, unwrap } from '@/api/client'

/** The project's grants. Owners and platform admins only. */
export const grantsQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'grants'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/grants', {
          params: { path: { project_id: project } },
        }),
      ),
    refetchInterval: (query) =>
      query.state.data?.some((grant) => grant.state === 'not_applied') ? 3000 : false,
  })

/** The project's changes of people, groups and grants that the catalog server does not have yet. */
export const waitingChangesQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'grants', 'waiting'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/grants/waiting', {
          params: { path: { project_id: project } },
        }),
      ),
    refetchInterval: (query) => (query.state.data?.length ? 3000 : false),
  })

/** Fetches the grants again, with the waiting changes, whose key starts with theirs. */
export function useRefreshGrants(project: string) {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: grantsQuery(project).queryKey })
}

export function useGiveGrant(project: string) {
  const queryClient = useQueryClient()
  const refresh = useRefreshGrants(project)
  return useMutation({
    mutationFn: (body: GrantGive) =>
      unwrap(
        api.PUT('/api/v1/projects/{project_id}/grants', {
          params: { path: { project_id: project } },
          body,
        }),
      ),
    onSuccess: ({ object }) => {
      // Write on a namespace creates it when it is not there.
      void queryClient.invalidateQueries({
        queryKey: ['projects', project, 'catalogs', object.catalog, 'namespaces'],
      })
      return refresh()
    },
  })
}

export function useTakeGrant(project: string) {
  const refresh = useRefreshGrants(project)
  return useMutation({
    /** Whether it is applied already, and not only saved. */
    mutationFn: async (grantId: string) => {
      const request = api.DELETE('/api/v1/projects/{project_id}/grants/{grant_id}', {
        params: { path: { project_id: project, grant_id: grantId } },
      })
      await unwrap(request)
      return (await request).response.status !== 202
    },
    // Also when it fails: someone else may have taken it already.
    onSettled: refresh,
  })
}
