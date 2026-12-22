import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { EmptyState } from '@/components/ui/EmptyState'
import { TargetEditorActions } from '@/features/versions/TargetEditorActions'
import { workspacesQuery } from '@/features/workspaces/api'
import { WorkspaceFileEditor } from '@/features/workspaces/WorkspaceFileEditor'
import { parseTreeId } from '@/features/workspaces/workspacePaths'

export const Route = createFileRoute('/p/$project/workspace/$')({
  component: WorkspaceFilePage,
})

function WorkspaceFilePage() {
  const { project, _splat } = Route.useParams()
  const { data: workspaces } = useSuspenseQuery(workspacesQuery(project))
  const parsed = _splat ? parseTreeId(_splat) : null
  const workspace = workspaces.find(({ id }) => id === parsed?.workspace)

  if (!parsed || !workspace) {
    return (
      <EmptyState title="Workspace not found" className="m-8">
        It was deleted, or it is not yours to open. Choose a file in the panel.
      </EmptyState>
    )
  }
  if (parsed.folder) {
    return (
      <EmptyState title="File not found" className="m-8">
        Choose a file in the panel.
      </EmptyState>
    )
  }

  return (
    <WorkspaceFileEditor
      key={_splat}
      project={project}
      workspace={workspace}
      path={parsed.path}
      // Runs and versions come from shared workspaces only.
      actions={
        !workspace.private && (
          <TargetEditorActions project={project} workspace={workspace.id} path={parsed.path} />
        )
      }
    />
  )
}
