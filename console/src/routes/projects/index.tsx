import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { meQuery } from '@/api/me'
import { projectsQuery } from '@/features/projects/api'
import { Icon } from '@/components/Icon'
import { PageHeader } from '@/components/PageHeader'
import { StatusBadge } from '@/components/StatusBadge'
import { formatDateTime } from '@/lib/format'
import { buttonStyles } from '@/lib/styles'
import { EmptyState } from '@/components/ui/EmptyState'

export const Route = createFileRoute('/projects/')({
  loader: ({ context }) =>
    Promise.all([
      context.queryClient.ensureQueryData(projectsQuery()),
      context.queryClient.ensureQueryData(meQuery()),
    ]),
  component: ProjectsPage,
})

function ProjectsPage() {
  const { data: projects } = useSuspenseQuery(projectsQuery())
  const { data: me } = useSuspenseQuery(meQuery())

  return (
    <>
      <PageHeader
        title="Projects"
        action={
          me.is_platform_admin && (
            <Link to="/projects/new" className={buttonStyles()}>
              <Icon name="plus" />
              New project
            </Link>
          )
        }
      />
      {projects.length === 0 ? (
        <EmptyState
          title="No projects"
          action={
            me.is_platform_admin && (
              <Link to="/projects/new" className={buttonStyles('quiet')}>
                <Icon name="plus" />
                New project
              </Link>
            )
          }
        >
          {!me.is_platform_admin &&
            'Ask a project owner or a platform admin to add you. Endpoints shared with you are under Shared with me.'}
        </EmptyState>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Slug</th>
              <th>Status</th>
              <th>Created</th>
            </tr>
          </thead>
          <tbody>
            {projects.map((project) => (
              <tr key={project.id}>
                <td>
                  <Link to="/p/$project" params={{ project: project.slug }}>
                    {project.display_name}
                  </Link>
                </td>
                <td>
                  <code>{project.slug}</code>
                </td>
                <td>
                  <StatusBadge status={project.status} />
                </td>
                <td>{formatDateTime(project.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
