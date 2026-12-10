import { queryOptions } from '@tanstack/react-query'
import { api, unwrap } from '@/api/client'

/** The orchestrators running now; polled, as they come and go. */
export const orchestratorsQuery = () =>
  queryOptions({
    queryKey: ['orchestrators'],
    queryFn: () => unwrap(api.GET('/api/v1/orchestrators')),
    refetchInterval: 10_000,
  })
