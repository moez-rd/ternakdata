import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Outlet, useNavigate, useParams } from '@tanstack/react-router'
import { useCallback, useMemo, useRef, useState, type ComponentProps } from 'react'
import type { Workspace } from '@/api/client'
import { Icon } from '@/components/Icon'
import { Explorer } from '@/components/templates/Explorer'
import { AlertDialogContent } from '@/components/ui/AlertDialog'
import { Button } from '@/components/ui/Button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@/components/ui/Menu'
import { Tooltip } from '@/components/ui/Tooltip'
import { fileTypesQuery, workspacesQuery } from '@/features/workspaces/api'
import { WorkspaceDialogs } from '@/features/workspaces/WorkspaceDialogs'
import type { ExplorerEffect } from '@/features/workspaces/workspaceExplorer'
import {
  useWorkspaceExplorer,
  useWorkspaceExplorerState,
} from '@/features/workspaces/workspaceExplorerContext'
import { WorkspaceExplorerProvider } from '@/features/workspaces/WorkspaceExplorerProvider'
import {
  WorkspaceManageDialogs,
  type WorkspaceAction,
} from '@/features/workspaces/WorkspaceManageDialogs'
import {
  fileIcon,
  newFileLabel,
  treeId,
  workspaceFileLink,
} from '@/features/workspaces/workspacePaths'
import { WorkspaceTree } from '@/features/workspaces/WorkspaceTree'
import { toast } from '@/lib/toast'

type FinalFocus = ComponentProps<typeof AlertDialogContent>['finalFocus']

export const Route = createFileRoute('/p/$project/workspace')({
  staticData: { template: true },
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(workspacesQuery(params.project)),
      context.queryClient.ensureQueryData(fileTypesQuery()),
    ]),
  component: WorkspaceExplorerRoute,
})

function WorkspaceExplorerRoute() {
  const { project } = Route.useParams()
  return <WorkspaceExplorerPage key={project} project={project} />
}

function WorkspaceExplorerPage({ project }: { project: string }) {
  const params = useParams({ strict: false })
  const navigate = useNavigate()
  const { data: workspaces } = useSuspenseQuery(workspacesQuery(project))
  const { data: types } = useSuspenseQuery(fileTypesQuery())
  const shown = useMemo(
    () => [
      ...workspaces.filter((workspace) => !workspace.private),
      ...workspaces.filter((workspace) => workspace.private),
    ],
    [workspaces],
  )

  const handleEffect = useCallback(
    (effect: ExplorerEffect) => {
      if (effect.notice) {
        toast.add({
          type: effect.notice.tone === 'error' ? 'error' : undefined,
          title: effect.notice.title,
          description: effect.notice.description,
        })
      }
      if (effect.navigateTo) {
        void navigate(
          effect.navigateTo.kind === 'file'
            ? workspaceFileLink(project, effect.navigateTo.workspace, effect.navigateTo.path)
            : {
                to: '/p/$project/workspace',
                params: { project },
                ignoreBlocker: effect.navigateTo.ignoreBlocker,
              },
        )
      }
    },
    [navigate, project],
  )

  return (
    <WorkspaceExplorerProvider
      project={project}
      workspaces={shown}
      fileTypes={types}
      openFile={params._splat}
      onEffect={handleEffect}
    >
      <WorkspaceExplorerShell project={project} workspaces={shown} openFile={params._splat} />
    </WorkspaceExplorerProvider>
  )
}

function WorkspaceExplorerShell({
  project,
  workspaces,
  openFile,
}: {
  project: string
  workspaces: readonly Workspace[]
  openFile: string | undefined
}) {
  const explorer = useWorkspaceExplorer()
  const navigate = useNavigate()
  const openSignal = useWorkspaceExplorerState((snap) => snap.explorerOpenSignal)
  const treeRef = useRef<HTMLUListElement>(null)
  const [action, setAction] = useState<WorkspaceAction | null>(null)

  const finalFocus: FinalFocus = () =>
    treeRef.current?.querySelector<HTMLElement>('[role="treeitem"][tabindex="0"]') ?? true

  async function leave({ id }: Workspace) {
    if (openFile?.startsWith(treeId(id))) {
      // The file is gone, so edits not saved do not hold it open.
      await navigate({ to: '/p/$project/workspace', params: { project }, ignoreBlocker: true })
    }
  }

  const createMenu = (
    <Menu>
      <Tooltip label="Create or upload">
        <MenuTrigger
          render={
            <Button
              type="button"
              variant="quiet"
              size="sm"
              iconOnly
              aria-label="Create or upload"
              className="size-7 border-transparent text-muted hover:text-text"
            />
          }
        >
          <Icon name="plus" />
        </MenuTrigger>
      </Tooltip>
      <MenuContent
        align="end"
        className="min-w-44"
        finalFocus={() => !explorer.isEditingInline()}
      >
        {explorer.fileTypes.map((type) => (
          <MenuItem key={type.extension} onClick={() => explorer.startNewFile(type.extension)}>
            <Icon name={fileIcon(type.extension)} />
            {newFileLabel(type)}
          </MenuItem>
        ))}
        <MenuSeparator />
        <MenuItem onClick={() => explorer.startNewFolder()}>
          <Icon name="folder-new" />
          New folder
        </MenuItem>
        <MenuItem onClick={() => explorer.openUpload()}>
          <Icon name="upload" />
          Upload
        </MenuItem>
        <MenuSeparator />
        <MenuItem onClick={() => setAction({ kind: 'new' })}>
          <Icon name="workspace-private" />
          New workspace
        </MenuItem>
      </MenuContent>
    </Menu>
  )

  return (
    <>
      <Explorer
        name="workspace"
        label="Workspace files"
        title="Workspace"
        actions={createMenu}
        openSignal={openSignal}
        panel={
          <WorkspaceTree
            workspaces={workspaces}
            onRename={(workspace) => setAction({ kind: 'rename', workspace })}
            onDelete={(workspace) => setAction({ kind: 'delete', workspace })}
            treeRef={treeRef}
          />
        }
      >
        <Outlet />
      </Explorer>
      <WorkspaceDialogs workspaces={workspaces} finalFocus={finalFocus} />
      <WorkspaceManageDialogs
        project={project}
        action={action}
        mayAddPrivate={workspaces.some((workspace) => workspace.private)}
        onClose={() => setAction(null)}
        // What is created next goes into it.
        onCreated={({ id }) => explorer.activate({ workspace: id, path: '', folder: true })}
        leave={leave}
        finalFocus={finalFocus}
      />
    </>
  )
}
