import { createFileRoute, Link, notFound, Outlet } from '@tanstack/react-router'
import { ApiError } from '../../../api/client'
import { meQuery } from '../../../api/me'
import { membersQuery } from '../../../api/members'
import { projectQuery } from '../../../api/projects'
import { Card } from '../../../components/Card'

export const Route = createFileRoute('/p/$project')({
  loader: async ({ context, params }) => {
    try {
      await context.queryClient.ensureQueryData(projectQuery(params.project))
      // Who may do what on the project's pages (useCanManageProject).
      await Promise.all([
        context.queryClient.ensureQueryData(membersQuery(params.project)),
        context.queryClient.ensureQueryData(meQuery()),
      ])
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: ProjectNotFound,
  // The project's pages are in the sidebar.
  component: Outlet,
})

function ProjectNotFound() {
  const { project: slug } = Route.useParams()

  return (
    <Card>
      <h2>Project not found</h2>
      <p>
        There is no project with the slug <code>{slug}</code>, or you are not a member of it.
      </p>
      <Link to="/projects">Back to projects</Link>
    </Card>
  )
}
