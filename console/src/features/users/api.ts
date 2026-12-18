import { queryOptions, useMutation, useQueryClient } from '@tanstack/react-query'
import { api, unwrap, type UserCreate } from '@/api/client'

/** Registered users. Platform admins only. */
export const usersQuery = () =>
  queryOptions({
    queryKey: ['users'],
    queryFn: () => unwrap(api.GET('/api/v1/users')),
  })

function useRefreshUsers() {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: usersQuery().queryKey })
}

export function useRegisterUser() {
  const refresh = useRefreshUsers()
  return useMutation({
    mutationFn: (body: UserCreate) => unwrap(api.POST('/api/v1/users', { body })),
    onSuccess: refresh,
  })
}

export function useSetPlatformAdmin() {
  const refresh = useRefreshUsers()
  return useMutation({
    mutationFn: ({ userId, isPlatformAdmin }: { userId: string; isPlatformAdmin: boolean }) =>
      unwrap(
        api.PATCH('/api/v1/users/{user_id}', {
          params: { path: { user_id: userId } },
          body: { is_platform_admin: isPlatformAdmin },
        }),
      ),
    onSuccess: refresh,
  })
}

export function useRemoveUser() {
  const refresh = useRefreshUsers()
  return useMutation({
    mutationFn: (userId: string) =>
      unwrap(api.DELETE('/api/v1/users/{user_id}', { params: { path: { user_id: userId } } })),
    onSuccess: refresh,
  })
}
