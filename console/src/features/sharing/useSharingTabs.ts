import { useSuspenseQuery, type QueryClient } from '@tanstack/react-query'
import type { TabLink } from '@/components/ui/Tabs'
import { collectionsQuery, endpointsQuery, protocolsQuery } from '@/features/sharing/api'

/** What both lists of Data sharing show: either counts the other's rows. */
export function loadSharing(queryClient: QueryClient, project: string) {
  return Promise.all([
    queryClient.ensureQueryData(endpointsQuery(project)),
    queryClient.ensureQueryData(collectionsQuery(project)),
    queryClient.ensureQueryData(protocolsQuery),
  ])
}

/** The two lists of Data sharing, each a tab. */
export function useSharingTabs(project: string): TabLink[] {
  const { data: endpoints } = useSuspenseQuery(endpointsQuery(project))
  const { data: collections } = useSuspenseQuery(collectionsQuery(project))
  return [
    {
      label: 'Query endpoints',
      to: '/p/$project/sharing/endpoints',
      params: { project },
      count: endpoints.length,
    },
    {
      label: 'Collections',
      to: '/p/$project/sharing/collections',
      params: { project },
      count: collections.length,
    },
  ]
}
