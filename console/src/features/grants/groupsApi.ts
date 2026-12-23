import { queryOptions, useMutation, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from '@/api/client'
import { useRefreshGrants } from '@/features/grants/api'

/** The groups that the project's owners made, with their members. Owners and platform admins
 * only. */
export const groupsQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'groups'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/groups', {
          params: { path: { project_id: project } },
        }),
      ),
  })

/** The grants too: they name the groups, go with them, and list the changes that wait. */
function useRefreshGroups(project: string) {
  const queryClient = useQueryClient()
  const refreshGrants = useRefreshGrants(project)
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: groupsQuery(project).queryKey }),
      refreshGrants(),
    ])
}

export function useCreateGroup(project: string) {
  const refresh = useRefreshGroups(project)
  return useMutation({
    mutationFn: (name: string) =>
      unwrap(
        api.POST('/api/v1/projects/{project_id}/groups', {
          params: { path: { project_id: project } },
          body: { display_name: name },
        }),
      ),
    onSuccess: refresh,
  })
}

export function useRenameGroup(project: string, id: string) {
  const refresh = useRefreshGroups(project)
  return useMutation({
    mutationFn: (name: string) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_id}/groups/{group_id}', {
          params: { path: { project_id: project, group_id: id } },
          body: { display_name: name },
        }),
      ),
    onSuccess: refresh,
  })
}

export function useDeleteGroup(project: string, id: string) {
  const refresh = useRefreshGroups(project)
  // Takes the typed name, as DeleteDialog passes it, but the API asks for no confirmation.
  return useMutation<unknown, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_id}/groups/{group_id}', {
          params: { path: { project_id: project, group_id: id } },
        }),
      ),
    onSuccess: refresh,
  })
}

export function useAddToGroup(project: string, id: string) {
  const refresh = useRefreshGroups(project)
  return useMutation({
    mutationFn: (userId: string) =>
      unwrap(
        api.PUT('/api/v1/projects/{project_id}/groups/{group_id}/members/{user_id}', {
          params: { path: { project_id: project, group_id: id, user_id: userId } },
        }),
      ),
    onSuccess: refresh,
  })
}

export function useTakeOutOfGroup(project: string, id: string) {
  const refresh = useRefreshGroups(project)
  return useMutation({
    mutationFn: (userId: string) =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_id}/groups/{group_id}/members/{user_id}', {
          params: { path: { project_id: project, group_id: id, user_id: userId } },
        }),
      ),
    onSuccess: refresh,
  })
}
