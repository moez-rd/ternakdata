import { useSuspenseQuery } from '@tanstack/react-query'
import type { TabLink } from '@/components/ui/Tabs'
import { grantsQuery } from '@/features/grants/api'
import { groupsQuery } from '@/features/grants/groupsApi'
import { useProjectCrumb } from '@/features/projects/useProjectCrumb'

/** The header that both lists of the Access page share, as `ListPage` takes it. */
export function useAccessHeader(project: string) {
  const crumb = useProjectCrumb(project)
  const { data: grants } = useSuspenseQuery(grantsQuery(project))
  const { data: groups } = useSuspenseQuery(groupsQuery(project))
  const tabs: TabLink[] = [
    { label: 'Grants', to: '/p/$project/access', params: { project }, count: grants.length },
    { label: 'Groups', to: '/p/$project/access/groups', params: { project }, count: groups.length },
  ]
  return { breadcrumb: [crumb, { label: 'Access' }], title: 'Access', tabs }
}
