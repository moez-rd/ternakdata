import { queryOptions, useMutation, useQueryClient } from '@tanstack/react-query'
import { api, unwrap, type ServiceAccountCreate, type TokenCreate } from '@/api/client'

/** Service accounts and their tokens. Platform admins only. */
export const serviceAccountsQuery = () =>
  queryOptions({
    queryKey: ['service-accounts'],
    queryFn: () => unwrap(api.GET('/api/v1/service-accounts')),
  })

export const serviceAccountQuery = (id: string) =>
  queryOptions({
    queryKey: ['service-accounts', id],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/service-accounts/{account_id}', {
          params: { path: { account_id: id } },
        }),
      ),
  })

export const tokensQuery = (id: string) =>
  queryOptions({
    queryKey: ['service-accounts', id, 'tokens'],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/service-accounts/{account_id}/tokens', {
          params: { path: { account_id: id } },
        }),
      ),
  })

function useRefreshServiceAccounts() {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: serviceAccountsQuery().queryKey })
}

export function useCreateServiceAccount() {
  const refresh = useRefreshServiceAccounts()
  return useMutation({
    mutationFn: (body: ServiceAccountCreate) =>
      unwrap(api.POST('/api/v1/service-accounts', { body })),
    onSuccess: refresh,
  })
}

export function useRenameServiceAccount(id: string) {
  const refresh = useRefreshServiceAccounts()
  return useMutation({
    mutationFn: (name: string) =>
      unwrap(
        api.PATCH('/api/v1/service-accounts/{account_id}', {
          params: { path: { account_id: id } },
          body: { name },
        }),
      ),
    onSuccess: refresh,
  })
}

export function useDeleteServiceAccount(id: string) {
  const queryClient = useQueryClient()
  // Called with the name typed to confirm, as DeleteForm does; the API needs only the id.
  return useMutation<unknown, Error, string>({
    mutationFn: () =>
      unwrap(
        api.DELETE('/api/v1/service-accounts/{account_id}', {
          params: { path: { account_id: id } },
        }),
      ),
    onSuccess: () => {
      queryClient.removeQueries({ queryKey: serviceAccountQuery(id).queryKey })
      return queryClient.invalidateQueries({
        queryKey: serviceAccountsQuery().queryKey,
        exact: true,
      })
    },
  })
}

function useRefreshTokens(id: string) {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: tokensQuery(id).queryKey })
}

export function useCreateToken(id: string) {
  const refresh = useRefreshTokens(id)
  return useMutation({
    mutationFn: (body: TokenCreate) =>
      unwrap(
        api.POST('/api/v1/service-accounts/{account_id}/tokens', {
          params: { path: { account_id: id } },
          body,
        }),
      ),
    onSuccess: refresh,
  })
}

export function useRevokeToken(id: string) {
  const refresh = useRefreshTokens(id)
  return useMutation({
    mutationFn: (tokenId: string) =>
      unwrap(
        api.DELETE('/api/v1/service-accounts/{account_id}/tokens/{token_id}', {
          params: { path: { account_id: id, token_id: tokenId } },
        }),
      ),
    onSuccess: refresh,
  })
}
