import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { meQuery } from '@/api/me'
import { EmptyState } from '@/components/ui/EmptyState'
import { TransformationEditorActions } from '@/features/transformations/EditorActions'
import { workspacesQuery } from '@/features/workspaces/api'
import { WorkspaceFileEditor } from '@/features/workspaces/WorkspaceFileEditor'
import { mineLabel, parseTreeId } from '@/features/workspaces/workspacePaths'

export const Route = createFileRoute('/p/$project/workspace/$')({
  component: WorkspaceFilePage,
})

function WorkspaceFilePage() {
  const { project, _splat } = Route.useParams()
  const { data: workspaces } = useSuspenseQuery(workspacesQuery(project))
  const { data: me } = useQuery(meQuery())
  const privateLabel = mineLabel(me)
  const parsed = _splat ? parseTreeId(_splat) : null

  if (!parsed || parsed.folder || !parsed.path) {
    return (
      <EmptyState title="File not found" className="m-8">
        Choose a file from <strong>Shared</strong> or <strong>{privateLabel}</strong> in the panel.
      </EmptyState>
    )
  }

  const target =
    parsed.scope === 'mine'
      ? workspaces.find((workspace) => workspace.private)
      : workspaces.find((workspace) => !workspace.private)

  if (!target) {
    return (
      <EmptyState title="Private workspace unavailable" className="m-8">
        Only signed-in project members have a private workspace (<strong>{privateLabel}</strong>).
      </EmptyState>
    )
  }

  return (
    <WorkspaceFileEditor
      key={_splat}
      project={project}
      workspace={{ project, id: target.id }}
      scope={parsed.scope}
      path={parsed.path}
      // Runs and versions come from the shared workspace only.
      actions={
        parsed.scope === 'shared' && (
          <TransformationEditorActions project={project} path={parsed.path} />
        )
      }
    />
  )
}
