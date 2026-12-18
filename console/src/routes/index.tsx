import { createFileRoute, redirect } from '@tanstack/react-router'
import { projectsQuery } from '@/features/projects/api'
import { pickDefaultProject } from '@/features/projects/lastProject'

export const Route = createFileRoute('/')({
  beforeLoad: async ({ context }) => {
    const projects = await context.queryClient.ensureQueryData(projectsQuery())
    const target = pickDefaultProject(projects)
    if (target) {
      throw redirect({ to: '/p/$project', params: { project: target.slug } })
    }
    throw redirect({ to: '/projects' })
  },
})
