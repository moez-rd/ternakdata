import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import type { Workspace } from '@/api/client'
import { useCanManageProject } from '@/features/projects/api'
import {
  fileTypesQuery,
  useDeleteWorkspace,
  useRenameWorkspace,
  WORKSPACE_NAME_PATTERN,
  workspaceSlug,
  workspacesQuery,
  workspaceTitle,
  type WorkspaceRef,
} from '@/features/workspaces/api'
import { DeleteForm } from '@/components/DeleteForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { PageHeader } from '@/components/PageHeader'
import { WorkspaceFileEditor } from '@/features/workspaces/WorkspaceFileEditor'
import { WorkspaceTree, type Item } from '@/features/workspaces/WorkspaceTree'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'

type WorkspaceSearch = { file?: string }

export const Route = createFileRoute('/p/$project/workspaces/$workspace')({
  // The open file's path in the workspace.
  validateSearch: (search: Record<string, unknown>): WorkspaceSearch =>
    typeof search.file === 'string' && search.file ? { file: search.file } : {},
  loader: async ({ context, params }) => {
    const [workspaces] = await Promise.all([
      context.queryClient.ensureQueryData(workspacesQuery(params.project)),
      context.queryClient.ensureQueryData(fileTypesQuery()),
    ])
    if (!workspaces.some((workspace) => workspaceSlug(workspace) === params.workspace)) {
      throw notFound()
    }
  },
  staticData: { editor: true },
  notFoundComponent: WorkspaceNotFound,
  component: WorkspacePage,
})

function WorkspacePage() {
  const { project, workspace: slug } = Route.useParams()
  const { data: workspaces } = useSuspenseQuery(workspacesQuery(project))
  const workspace = workspaces.find((each) => workspaceSlug(each) === slug)

  // Gone from the list after a rename or a delete, until the page moves on.
  return workspace ? <WorkspaceView workspace={workspace} /> : null
}

function WorkspaceView({ workspace }: { workspace: Workspace }) {
  const { project } = Route.useParams()
  const { file } = Route.useSearch()
  const navigate = useNavigate({ from: Route.fullPath })
  const canManage = useCanManageProject(project)
  const remove = useDeleteWorkspace({ project, id: workspace.id })
  const [unsaved, setUnsaved] = useState(false)
  const ref: WorkspaceRef = { project, id: workspace.id }

  const open = (path: string | undefined, ignoreBlocker = false) =>
    navigate({ search: path ? { file: path } : {}, ignoreBlocker })

  // Whether `item` is the open file or a folder it is in.
  const holdsOpenFile = (item: Item) =>
    file !== undefined && (item.folder ? file.startsWith(item.path) : file === item.path)

  return (
    <>
      <PageHeader
        back={
          <Link to="/p/$project/workspaces" params={{ project }}>
            Workspaces
          </Link>
        }
        title={workspaceTitle(workspace)}
      />
      <div className="mt-4 grid h-[calc(100vh-10rem)] min-h-[28rem] grid-cols-[16rem_minmax(0,1fr)] gap-4 max-md:h-auto max-md:grid-cols-1">
        <WorkspaceTree
          key={workspace.id}
          workspace={ref}
          openFile={file}
          unsavedFile={unsaved ? file : undefined}
          onOpen={(path) => open(path)}
          onMoved={(from, to) => {
            if (file && holdsOpenFile(from)) {
              open(from.folder ? to + file.slice(from.path.length) : to)
            }
          }}
          // Deleting was confirmed: what was not saved of it goes too.
          onDeleted={(item) => holdsOpenFile(item) && open(undefined, true)}
        />
        {file ? (
          <WorkspaceFileEditor
            key={file}
            workspace={ref}
            path={file}
            onUnsavedChange={setUnsaved}
          />
        ) : (
          <p className="text-muted">
            Open a file from the tree, or make one with <strong>New file</strong>.
          </p>
        )}
      </div>
      {canManage && !workspace.private && workspace.name && (
        <>
          <RenameWorkspaceForm workspace={ref} name={workspace.name} />
          <DeleteForm
            noun="workspace"
            slug={workspace.name}
            remove={remove}
            onDeleted={() =>
              navigate({ to: '/p/$project/workspaces', params: { project }, ignoreBlocker: true })
            }
          >
            <p>This deletes the workspace and every file in it. It cannot be undone.</p>
          </DeleteForm>
        </>
      )}
    </>
  )
}

function RenameWorkspaceForm({ workspace, name }: { workspace: WorkspaceRef; name: string }) {
  const navigate = useNavigate()
  const rename = useRenameWorkspace(workspace)
  const [newName, setNewName] = useState(name)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    rename.mutate(newName, {
      onSuccess: (renamed) =>
        navigate({
          to: '/p/$project/workspaces/$workspace',
          params: { project: workspace.project, workspace: workspaceSlug(renamed) },
          search: (search) => search,
          replace: true,
        }),
    })
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>Rename</h2>
      <label>
        Name
        <input
          required
          pattern={WORKSPACE_NAME_PATTERN}
          value={newName}
          onChange={(event) => setNewName(event.target.value)}
        />
      </label>
      <ErrorMessage error={rename.error} />
      <Button type="submit" disabled={rename.isPending || newName === name}>
        {rename.isPending ? 'Renaming…' : 'Rename workspace'}
      </Button>
    </Card>
  )
}

function WorkspaceNotFound() {
  const { project, workspace } = Route.useParams()

  return (
    <Card>
      <h2>Workspace not found</h2>
      <p>
        There is no workspace <code>{workspace}</code> in this project for you.
      </p>
      <Link to="/p/$project/workspaces" params={{ project }}>
        Back to workspaces
      </Link>
    </Card>
  )
}
