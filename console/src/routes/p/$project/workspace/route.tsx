import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Outlet, useNavigate, useParams } from '@tanstack/react-router'
import { useCallback, useRef, type ComponentProps } from 'react'
import { Icon } from '@/components/Icon'
import { Explorer } from '@/components/templates/Explorer'
import { AlertDialogContent } from '@/components/ui/AlertDialog'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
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
import { fileIcon, newFileLabel, workspaceFileLink } from '@/features/workspaces/workspacePaths'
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
  const mine = workspaces.find((workspace) => workspace.private)
  const shared = workspaces.find((workspace) => !workspace.private)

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
            ? workspaceFileLink(project, effect.navigateTo.scope, effect.navigateTo.path)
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

  if (!shared) {
    return (
      <Card className="m-8">
        <h2>Shared workspace missing</h2>
        <p className="text-muted">This project has no shared workspace yet.</p>
      </Card>
    )
  }

  return (
    <WorkspaceExplorerProvider
      project={project}
      shared={shared}
      mine={mine}
      fileTypes={types}
      openFile={params._splat}
      onEffect={handleEffect}
    >
      <WorkspaceExplorerShell />
    </WorkspaceExplorerProvider>
  )
}

function WorkspaceExplorerShell() {
  const explorer = useWorkspaceExplorer()
  const openSignal = useWorkspaceExplorerState((snap) => snap.explorerOpenSignal)
  const treeRef = useRef<HTMLUListElement>(null)

  const finalFocus: FinalFocus = () =>
    treeRef.current?.querySelector<HTMLElement>('[role="treeitem"][tabindex="0"]') ?? true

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
        panel={<WorkspaceTree treeRef={treeRef} />}
      >
        <Outlet />
      </Explorer>
      <WorkspaceDialogs finalFocus={finalFocus} />
    </>
  )
}
