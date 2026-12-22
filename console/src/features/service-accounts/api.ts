import { queryOptions, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  api,
  unwrap,
  type ServiceAccountCreate,
  type ServiceAccountUpdate,
  type TokenCreate,
} from '@/api/client'
import { membersQuery } from '@/features/projects/api'

/** A project's service accounts. Every member sees them; owners change them. */
export const serviceAccountsQuery = (project: string) =>
  queryOptions({
    queryKey: ['projects', project, 'service-accounts'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/service-accounts', {
          params: { path: { project_id: project } },
        }),
      ),
  })

export const serviceAccountQuery = (project: string, id: string) =>
  queryOptions({
    queryKey: ['projects', project, 'service-accounts', id],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/service-accounts/{account_id}', {
          params: { path: { project_id: project, account_id: id } },
        }),
      ),
  })

/** Owners only. */
export const tokensQuery = (project: string, id: string) =>
  queryOptions({
    queryKey: ['projects', project, 'service-accounts', id, 'tokens'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/service-accounts/{account_id}/tokens', {
          params: { path: { project_id: project, account_id: id } },
        }),
      ),
  })

/** Refreshes the accounts, and the project's members, which they are too. */
function useRefreshAccounts(project: string) {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: serviceAccountsQuery(project).queryKey }),
      queryClient.invalidateQueries({ queryKey: membersQuery(project).queryKey }),
    ])
}

export function useCreateServiceAccount(project: string) {
  const refresh = useRefreshAccounts(project)
  return useMutation({
    mutationFn: (body: ServiceAccountCreate) =>
      unwrap(
        api.POST('/api/v1/projects/{project_id}/service-accounts', {
          params: { path: { project_id: project } },
          body,
        }),
      ),
    onSuccess: refresh,
  })
}

export function useUpdateServiceAccount(project: string, id: string) {
  const refresh = useRefreshAccounts(project)
  return useMutation({
    mutationFn: (body: ServiceAccountUpdate) =>
      unwrap(
        api.PATCH('/api/v1/projects/{project_id}/service-accounts/{account_id}', {
          params: { path: { project_id: project, account_id: id } },
          body,
        }),
      ),
    onSuccess: refresh,
  })
}

export function useDeleteServiceAccount(project: string, id: string) {
  const queryClient = useQueryClient()
  // Takes the typed name, as DeleteForm passes it, but the API asks for no confirmation.
  return useMutation<unknown, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_id}/service-accounts/{account_id}', {
          params: { path: { project_id: project, account_id: id } },
        }),
      ),
    onSuccess: () => {
      // The account's own cache entries are left for garbage collection: its page is still
      // open, and would fetch them again and get a 404.
      const { queryKey } = serviceAccountsQuery(project)
      queryClient.setQueryData(queryKey, (accounts) => accounts?.filter((a) => a.id !== id))
      return Promise.all([
        queryClient.invalidateQueries({ queryKey, exact: true }),
        queryClient.invalidateQueries({ queryKey: membersQuery(project).queryKey }),
      ])
    },
  })
}

/** Who was given use permission on it, for every member to see. */
export const accountUsersQuery = (project: string, id: string) =>
  queryOptions({
    queryKey: ['projects', project, 'service-accounts', id, 'users'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/projects/{project_id}/service-accounts/{account_id}/users', {
          params: { path: { project_id: project, account_id: id } },
        }),
      ),
  })

function useRefreshUsers(project: string, id: string) {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: accountUsersQuery(project, id).queryKey })
}

/** Gives a member use permission on it. */
export function useGiveUse(project: string, id: string) {
  const refresh = useRefreshUsers(project, id)
  return useMutation({
    mutationFn: (userId: string) =>
      unwrap(
        api.PUT('/api/v1/projects/{project_id}/service-accounts/{account_id}/users/{user_id}', {
          params: { path: { project_id: project, account_id: id, user_id: userId } },
        }),
      ),
    onSuccess: refresh,
  })
}

/** Takes it away from a member. */
export function useTakeUse(project: string, id: string) {
  const refresh = useRefreshUsers(project, id)
  return useMutation({
    mutationFn: (userId: string) =>
      unwrap(
        api.DELETE('/api/v1/projects/{project_id}/service-accounts/{account_id}/users/{user_id}', {
          params: { path: { project_id: project, account_id: id, user_id: userId } },
        }),
      ),
    onSuccess: refresh,
  })
}

function useRefreshTokens(project: string, id: string) {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: tokensQuery(project, id).queryKey })
}

export function useCreateToken(project: string, id: string) {
  const refresh = useRefreshTokens(project, id)
  return useMutation({
    mutationFn: (body: TokenCreate) =>
      unwrap(
        api.POST('/api/v1/projects/{project_id}/service-accounts/{account_id}/tokens', {
          params: { path: { project_id: project, account_id: id } },
          body,
        }),
      ),
    onSuccess: refresh,
  })
}

export function useRevokeToken(project: string, id: string) {
  const refresh = useRefreshTokens(project, id)
  return useMutation({
    mutationFn: (tokenId: string) =>
      unwrap(
        api.DELETE(
          '/api/v1/projects/{project_id}/service-accounts/{account_id}/tokens/{token_id}',
          { params: { path: { project_id: project, account_id: id, token_id: tokenId } } },
        ),
      ),
    onSuccess: refresh,
  })
}
