import { queryOptions, useMutation, useQueryClient } from '@tanstack/react-query'
import { api, type GrantGive, type MissingGrant, unwrap } from '@/api/client'
import { grantFor, reaches } from '@/features/grants/missing'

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

/** Fetches the grants again, with the waiting changes, whose key starts with theirs, and what
 * warns about missing ones. */
export function useRefreshGrants(project: string) {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: grantsQuery(project).queryKey }),
      ...['ingestions', 'transformations', 'endpoints'].map((warned) => {
        const queryKey = ['projects', project, warned]
        // Not on screen: gone, so that a page opened next does not show an old warning first.
        queryClient.removeQueries({ queryKey, type: 'inactive' })
        return queryClient.invalidateQueries({ queryKey })
      }),
    ])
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

/** Gives a service account a grant that a warning names, unless it got it since: giving `read`
 * would replace a `write` on the same object. */
export function useGiveMissing(project: string) {
  const queryClient = useQueryClient()
  const refresh = useRefreshGrants(project)
  const giving = useGiveGrant(project)
  return useMutation({
    mutationFn: async ({ account, grant }: { account: string; grant: MissingGrant }) => {
      const grants = await queryClient.fetchQuery({ ...grantsQuery(project), staleTime: 0 })
      if (reaches(account, grant.access, grant.object, grants, [])) {
        await refresh()
      } else {
        await giving.mutateAsync(grantFor(account, grant))
      }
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
