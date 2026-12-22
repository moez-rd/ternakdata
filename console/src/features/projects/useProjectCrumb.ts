import { useSuspenseQuery } from '@tanstack/react-query'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { projectQuery } from '@/features/projects/api'

/** The breadcrumb item of the project a page is in: its name, leading to its overview. */
export function useProjectCrumb(project: string): BreadcrumbItem {
  const { data } = useSuspenseQuery(projectQuery(project))
  return { label: data.display_name, to: '/p/$project', params: { project } }
}
