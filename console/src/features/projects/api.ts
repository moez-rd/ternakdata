import {
  type QueryClient,
  queryOptions,
  useMutation,
  useQueryClient,
  useSuspenseQuery,
} from '@tanstack/react-query'
import {
  api,
  type Me,
  type Member,
  type MemberAdd,
  type Project,
  type ProjectCreate,
  type ProjectRole,
  unwrap,
} from '@/api/client'
import { meQuery } from '@/api/me'

export const projectsQuery = () =>
  queryOptions({
    queryKey: ['projects'],
    queryFn: () => unwrap(api.GET('/api/v1/projects')),
  })

export const projectQuery = (id: string) =>
  queryOptions({
    queryKey: ['projects', id],
    queryFn: () => unwrap(api.GET('/api/v1/projects/{project_id}', { params: { path: { project_id: id } } })),
  })

/** Puts the project the API returned into the cache and refreshes the list. */
function saved(queryClient: QueryClient, project: Project) {
  queryClient.setQueryData(projectQuery(project.id).queryKey, project)
  return queryClient.invalidateQueries({ queryKey: projectsQuery().queryKey, exact: true })
}

export function useCreateProject() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ProjectCreate) => unwrap(api.POST('/api/v1/projects', { body })),
    onSuccess: (project) => saved(queryClient, project),
  })
}

export function useRenameProject(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (displayName: string) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_id}', {
          params: { path: { project_id: id } },
          body: { display_name: displayName },
        }),
      ),
    onSuccess: (project) => saved(queryClient, project),
  })
}

export function useRetryProject(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () =>
      unwrap(api.POST('/api/v1/projects/{project_id}/retry', { params: { path: { project_id: id } } })),
    onSuccess: (project) => saved(queryClient, project),
  })
}

export function useDeleteProject(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (confirmName: string) =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_id}', {
          params: { path: { project_id: id }, query: { confirm_name: confirmName } },
        }),
      ),
    onSuccess: () => {
      // The project's own cache entry is left for garbage collection: removing it now
      // would make the still-mounted project page fetch it again and get a 404.
      queryClient.setQueryData(projectsQuery().queryKey, (projects) =>
        projects?.filter((project) => project.id !== id),
      )
      return queryClient.invalidateQueries({ queryKey: projectsQuery().queryKey, exact: true })
    },
  })
}

export const membersQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'members'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/members', {
          params: { path: { project_id: project } },
        }),
      ),
  })

/**
 * Whether the logged-in user manages this project: an owner, or a platform admin.
 * Only hides what the API would refuse anyway; the API decides.
 */
export function canManageProject(me: Me, members: Member[]): boolean {
  if (me.is_platform_admin) {
    return true
  }
  return members.some((member) => member.user_id === me.user_id && member.role === 'owner')
}

export function useCanManageProject(project: string): boolean {
  const { data: me } = useSuspenseQuery(meQuery())
  const { data: members } = useSuspenseQuery(membersQuery(project))
  return canManageProject(me, members)
}

function useRefreshMembers(project: string) {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: membersQuery(project).queryKey })
}

export function useAddMember(project: string) {
  const refresh = useRefreshMembers(project)
  return useMutation({
    mutationFn: (body: MemberAdd) =>
      unwrap(
        api.POST('/api/v1/projects/{project_id}/members', {
          params: { path: { project_id: project } },
          body,
        }),
      ),
    onSuccess: refresh,
  })
}

export function useChangeRole(project: string) {
  const refresh = useRefreshMembers(project)
  return useMutation({
    mutationFn: ({ userId, role }: { userId: string; role: ProjectRole }) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_id}/members/{user_id}', {
          params: { path: { project_id: project, user_id: userId } },
          body: { role },
        }),
      ),
    onSuccess: refresh,
  })
}

export function useRemoveMember(project: string) {
  const queryClient = useQueryClient()
  const refresh = useRefreshMembers(project)
  return useMutation({
    mutationFn: (userId: string) =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_id}/members/{user_id}', {
          params: { path: { project_id: project, user_id: userId } },
        }),
      ),
    // Removing yourself can take the project away: the list of projects changes too.
    onSuccess: () =>
      Promise.all([
        refresh(),
        queryClient.invalidateQueries({ queryKey: ['projects'], exact: true }),
      ]),
  })
}
