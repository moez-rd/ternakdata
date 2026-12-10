import { queryOptions } from '@tanstack/react-query'
import { api, unwrap } from '@/api/client'

/** Who is logged in. Fetched once: it only changes by logging in or out. */
export const meQuery = () =>
  queryOptions({
    queryKey: ['me'],
    queryFn: () => unwrap(api.GET('/api/v1/me')),
    staleTime: Infinity,
  })
