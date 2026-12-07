import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, Outlet } from '@tanstack/react-router'
import { ApiError } from '../../../api/client'
import { meQuery } from '../../../api/me'
import { membersQuery, useCanManageProject } from '../../../api/members'
import { projectQuery } from '../../../api/projects'
import { StatusBadge } from '../../../components/StatusBadge'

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
  component: ProjectLayout,
})

function ProjectLayout() {
  const { project: slug } = Route.useParams()
  const { data: project } = useSuspenseQuery(projectQuery(slug))
  const canManage = useCanManageProject(slug)

  return (
    <>
      <p className="crumbs">
        <Link to="/projects">Projects</Link> / <code>{slug}</code>
      </p>
      <h1>
        {project.display_name} <StatusBadge status={project.status} />
      </h1>
      <nav className="tabs">
        <Link to="/p/$project" params={{ project: slug }} activeOptions={{ exact: true }}>
          Overview
        </Link>
        <Link to="/p/$project/catalogs" params={{ project: slug }}>
          Catalogs
        </Link>
        <Link to="/p/$project/connections" params={{ project: slug }}>
          Connections
        </Link>
        <Link to="/p/$project/pipelines" params={{ project: slug }}>
          Pipelines
        </Link>
        <Link to="/p/$project/transformations" params={{ project: slug }}>
          Transformations
        </Link>
        <Link to="/p/$project/jobs" params={{ project: slug }}>
          Jobs
        </Link>
        <Link to="/p/$project/query" params={{ project: slug }}>
          Query
        </Link>
        <Link to="/p/$project/endpoints" params={{ project: slug }}>
          Endpoints
        </Link>
        <Link to="/p/$project/members" params={{ project: slug }}>
          Members
        </Link>
        {canManage && (
          <Link to="/p/$project/settings" params={{ project: slug }}>
            Settings
          </Link>
        )}
      </nav>
      <Outlet />
    </>
  )
}

function ProjectNotFound() {
  const { project: slug } = Route.useParams()

  return (
    <section className="card">
      <h2>Project not found</h2>
      <p>
        There is no project with the slug <code>{slug}</code>, or you are not a member of it.
      </p>
      <Link to="/projects">Back to projects</Link>
    </section>
  )
}
