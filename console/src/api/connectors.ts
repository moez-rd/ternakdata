import { queryOptions, useSuspenseQuery } from '@tanstack/react-query'
import { api, unwrap, type Capability, type Connector } from '@/api/client'

/** Every kind of connection, with what it can do and the JSON Schemas of its forms. */
export const connectorsQuery = queryOptions({
  queryKey: ['connectors'],
  queryFn: () => unwrap(api.GET('/api/v1/connectors')),
  // They change only with a new control plane.
  staleTime: Infinity,
})

/** The connector of `kind`. Load connectorsQuery in the route's loader first. */
export function useConnector(kind: string): Connector {
  const { data: connectors } = useSuspenseQuery(connectorsQuery)
  const connector = connectors.find((c) => c.kind === kind)
  if (!connector) {
    throw new Error(`The control plane has no connector of kind ${kind}`)
  }
  return connector
}

export function can(connector: Connector, capability: Capability): boolean {
  return connector.capabilities.includes(capability)
}
