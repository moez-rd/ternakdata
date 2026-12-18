import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { PageHeader } from '@/components/PageHeader'
import { Card } from '@/components/ui/Card'
import { fileTypesQuery, workspacesQuery } from '@/features/workspaces/api'
import { WorkspaceFileEditor } from '@/features/workspaces/WorkspaceFileEditor'
import { WorkspaceTree } from '@/features/workspaces/WorkspaceTree'
import {
  parseOpenFile,
  parseTreeId,
  treeId,
  type ScopedItem,
} from '@/features/workspaces/workspacePaths'

type WorkspacesSearch = { file?: string }

export const Route = createFileRoute('/p/$project/workspaces/')({
  // The open file's tree id ("mine/a.sql" or "shared/a.sql").
  validateSearch: (search: Record<string, unknown>): WorkspacesSearch => {
    const file = parseOpenFile(search.file)
    return file ? { file } : {}
  },
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(workspacesQuery(params.project)),
      context.queryClient.ensureQueryData(fileTypesQuery()),
    ]),
  staticData: { editor: true },
  component: WorkspacesPage,
})

function WorkspacesPage() {
  const { project } = Route.useParams()
  const { file } = Route.useSearch()
  const navigate = useNavigate({ from: Route.fullPath })
  const { data: workspaces } = useSuspenseQuery(workspacesQuery(project))
  const [unsaved, setUnsaved] = useState(false)

  const mine = workspaces.find((workspace) => workspace.private)
  const shared = workspaces.find((workspace) => !workspace.private)
  if (!shared) {
    return (
      <Card>
        <h2>Shared workspace missing</h2>
        <p className="text-muted">This project has no shared workspace yet.</p>
      </Card>
    )
  }

  const parsedFile = file ? parseTreeId(file) : null
  const openTarget =
    parsedFile && !parsedFile.folder
      ? parsedFile.scope === 'mine'
        ? mine
        : shared
      : undefined

  const open = (nextFile: string | undefined, ignoreBlocker = false) =>
    navigate({ search: nextFile ? { file: nextFile } : {}, ignoreBlocker })

  // Whether `item` is the open file or a folder it is in.
  const holdsOpenFile = (item: ScopedItem) => {
    if (!parsedFile || parsedFile.scope !== item.scope) {
      return false
    }
    return item.folder ? parsedFile.path.startsWith(item.path) : parsedFile.path === item.path
  }

  return (
    <>
      <PageHeader title="Workspaces" />
      <div className="mt-4 grid h-[calc(100vh-10rem)] min-h-[28rem] grid-cols-[18rem_minmax(0,1fr)] gap-4 max-md:h-auto max-md:grid-cols-1">
        <WorkspaceTree
          key={project}
          project={project}
          mine={mine}
          shared={shared}
          openFile={file}
          unsavedFile={unsaved ? file : undefined}
          onOpen={(fileId) => void open(fileId)}
          onMoved={(from, toPath) => {
            if (parsedFile && holdsOpenFile(from)) {
              const nextPath = from.folder
                ? toPath + parsedFile.path.slice(from.path.length)
                : toPath
              void open(treeId(from.scope, nextPath))
            }
          }}
          // Deleting was confirmed: what was not saved of it goes too.
          onDeleted={(item) => holdsOpenFile(item) && void open(undefined, true)}
        />
        {parsedFile && openTarget ? (
          <WorkspaceFileEditor
            key={file}
            workspace={{ project, id: openTarget.id }}
            path={parsedFile.path}
            onUnsavedChange={setUnsaved}
          />
        ) : parsedFile?.scope === 'mine' && !mine ? (
          <p className="text-muted">
            Only signed-in project members have a private workspace (<code>Mine</code>).
          </p>
        ) : (
          <p className="text-muted">
            Open a file from <strong>Mine</strong> or <strong>Shared</strong>, or make one with{' '}
            <strong>New file</strong>.
          </p>
        )}
      </div>
    </>
  )
}
