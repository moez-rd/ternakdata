import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useCanManageProject } from '@/features/projects/api'
import { workspaceSlug, workspacesQuery, workspaceTitle } from '@/features/workspaces/api'
import { Icon } from '@/components/Icon'
import { PageHeader } from '@/components/PageHeader'
import { formatDateTime } from '@/lib/format'
import { buttonStyles } from '@/lib/styles'
import { EmptyState } from '@/components/ui/EmptyState'

export const Route = createFileRoute('/p/$project/workspaces/')({
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData(workspacesQuery(params.project)),
  component: WorkspacesPage,
})

function WorkspacesPage() {
  const { project } = Route.useParams()
  const { data: workspaces } = useSuspenseQuery(workspacesQuery(project))
  const canManage = useCanManageProject(project)

  return (
    <>
      <PageHeader
        title="Workspaces"
        action={
          canManage && (
            <Link to="/p/$project/workspaces/new" params={{ project }} className={buttonStyles()}>
              <Icon name="plus" />
              New workspace
            </Link>
          )
        }
      />
      <p className="text-muted">
        Code of the project: SQL, Python and notebooks. Each member has a private workspace;
        shared ones belong to every member.
      </p>
      {workspaces.length === 0 ? (
        <EmptyState
          title="No workspaces"
          action={
            canManage && (
              <Link to="/p/$project/workspaces/new" params={{ project }} className={buttonStyles('quiet')}>
                <Icon name="plus" />
                New workspace
              </Link>
            )
          }
        >
          Members get a private one when they join
          {canManage ? '; shared ones are yours to create.' : '; the project owners create shared ones.'}
        </EmptyState>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Kind</th>
              <th>Changed</th>
            </tr>
          </thead>
          <tbody>
            {workspaces.map((workspace) => (
              <tr key={workspace.id}>
                <td>
                  <Link
                    to="/p/$project/workspaces/$workspace"
                    params={{ project, workspace: workspaceSlug(workspace) }}
                  >
                    {workspaceTitle(workspace)}
                  </Link>
                </td>
                <td>{workspace.private ? 'Private: yours alone' : 'Shared'}</td>
                <td>{formatDateTime(workspace.updated_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
