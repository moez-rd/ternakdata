import { Link } from '@tanstack/react-router'
import { useWorkspaceName } from '@/features/workspaces/api'
import { workspaceFileLink } from '@/features/workspaces/workspacePaths'

/** Links to a file of a shared workspace, and says which workspace. */
export function WorkspaceFileLink({
  project,
  workspace,
  path,
}: {
  project: string
  /** The workspace's id. */
  workspace: string
  path: string
}) {
  const name = useWorkspaceName({ project, id: workspace })
  return (
    <>
      <Link {...workspaceFileLink(project, workspace, path)}>
        <code className="wrap-anywhere">{path}</code>
      </Link>
      {name && ` in ${name}`}
    </>
  )
}
