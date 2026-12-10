import {
  queryOptions,
  useMutation,
  useQueryClient,
  useSuspenseQuery,
} from '@tanstack/react-query'
import { api, unwrap, type Me, type Member, type MemberAdd, type ProjectRole } from '@/api/client'
import { meQuery } from '@/api/me'

export const membersQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'members'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_slug}/members', {
          params: { path: { project_slug: project } },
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
        api.POST('/api/v1/projects/{project_slug}/members', {
          params: { path: { project_slug: project } },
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
        api.PATCH('/api/v1/projects/{project_slug}/members/{user_id}', {
          params: { path: { project_slug: project, user_id: userId } },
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
        api.DELETE('/api/v1/projects/{project_slug}/members/{user_id}', {
          params: { path: { project_slug: project, user_id: userId } },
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
