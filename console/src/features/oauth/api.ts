import { queryOptions, useMutation, useQueryClient } from '@tanstack/react-query'
import { api, unwrap, type McpClientCreate } from '@/api/client'

/** An agent's sign-in request, waiting for the signed-in person's answer. Used once. */
export const authorizationQuery = (id: string) =>
  queryOptions({
    queryKey: ['authorizations', id],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/authorizations/{authorization_id}', {
          params: { path: { authorization_id: id } },
        }),
      ),
    retry: false,
    staleTime: Infinity,
  })

/** Answers the request, then leaves for the agent: with a code, or with access_denied. */
export function useDecide(id: string) {
  return useMutation({
    mutationFn: (allow: boolean) =>
      unwrap(
        api.POST('/api/v1/authorizations/{authorization_id}', {
          params: { path: { authorization_id: id } },
          body: { allow },
        }),
      ),
    onSuccess: ({ redirect_to }) => window.location.assign(redirect_to),
  })
}

/** The agents the signed-in person let act as them. */
export const connectedAppsQuery = () =>
  queryOptions({
    queryKey: ['connected-apps'],
    queryFn: () => unwrap(api.GET('/api/v1/connected-apps')),
  })

export function useDisconnectApp() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (appId: string) =>
      unwrap(
        api.DELETE('/api/v1/connected-apps/{app_id}', { params: { path: { app_id: appId } } }),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: connectedAppsQuery().queryKey }),
  })
}

/** MCP clients a platform admin registered. Platform admins only. */
export const mcpClientsQuery = () =>
  queryOptions({
    queryKey: ['mcp-clients'],
    queryFn: () => unwrap(api.GET('/api/v1/mcp-clients')),
  })

function useRefreshMcpClients() {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: mcpClientsQuery().queryKey })
}

export function useRegisterMcpClient() {
  const refresh = useRefreshMcpClients()
  return useMutation({
    mutationFn: (body: McpClientCreate) => unwrap(api.POST('/api/v1/mcp-clients', { body })),
    onSuccess: refresh,
  })
}

export function useDeleteMcpClient() {
  const queryClient = useQueryClient()
  const refresh = useRefreshMcpClients()
  return useMutation({
    mutationFn: (clientId: string) =>
      unwrap(
        api.DELETE('/api/v1/mcp-clients/{client_id}', {
          params: { path: { client_id: clientId } },
        }),
      ),
    // Its connected apps went with it: the admin's own may be among them.
    onSuccess: () =>
      Promise.all([
        refresh(),
        queryClient.invalidateQueries({ queryKey: connectedAppsQuery().queryKey }),
      ]),
  })
}
