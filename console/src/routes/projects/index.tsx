import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import type { Project } from '@/api/client'
import { meQuery } from '@/api/me'
import { Icon } from '@/components/Icon'
import { StatusBadge } from '@/components/StatusBadge'
import { ListPage, type ListColumn } from '@/components/templates/ListPage'
import { EmptyState } from '@/components/ui/EmptyState'
import { projectsQuery } from '@/features/projects/api'
import { formatDateTime } from '@/lib/format'
import { buttonStyles } from '@/lib/styles'

export const Route = createFileRoute('/projects/')({
  staticData: { template: true },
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

  const create = me.is_platform_admin ? (
    <Link to="/projects/new" className={buttonStyles()}>
      <Icon name="plus" />
      Create project
    </Link>
  ) : undefined

  const columns: ListColumn<Project>[] = [
    {
      header: 'Name',
      rowHeader: true,
      width: '34%',
      sortValue: (project) => project.display_name,
      cell: (project) => (
        <Link to="/p/$project" params={{ project: project.slug }}>
          {project.display_name}
        </Link>
      ),
    },
    {
      header: 'Slug',
      width: '24%',
      sortValue: (project) => project.slug,
      cell: (project) => <code>{project.slug}</code>,
    },
    {
      header: 'Status',
      width: '18%',
      sortValue: (project) => project.status,
      cell: (project) => <StatusBadge status={project.status} />,
    },
    {
      header: 'Created',
      sortValue: (project) => project.created_at,
      cell: (project) => (
        <span className="whitespace-nowrap tabular-nums">{formatDateTime(project.created_at)}</span>
      ),
    },
  ]

  return (
    <ListPage
      breadcrumb={[{ label: 'Projects' }]}
      title="Projects"
      action={create}
      noun={['project', 'projects']}
      rows={projects}
      columns={columns}
      rowKey={(project) => project.id}
      filterText={(project) => `${project.display_name} ${project.slug} ${project.status}`}
      filterPlaceholder="Filter by name, slug or status"
      initialSort={{ column: 0, direction: 'ascending' }}
      empty={
        <EmptyState
          title="No projects yet"
          action={
            me.is_platform_admin && (
              <Link to="/projects/new" className={buttonStyles('quiet')}>
                <Icon name="plus" />
                Create project
              </Link>
            )
          }
        >
          {!me.is_platform_admin &&
            'Ask a project owner or a platform admin to add you. Endpoints shared with you are under Shared with me.'}
        </EmptyState>
      }
    />
  )
}
