import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Outlet, useNavigate, useParams } from '@tanstack/react-router'
import { useCallback, useMemo, useRef, useState, type ComponentProps } from 'react'
import { Icon } from '@/components/Icon'
import { Explorer } from '@/components/templates/Explorer'
import { AlertDialogContent } from '@/components/ui/AlertDialog'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@/components/ui/Menu'
import { Tooltip } from '@/components/ui/Tooltip'
import { fileTypesQuery, workspacesQuery } from '@/features/workspaces/api'
import {
  WorkspaceActionsContext,
  type WorkspaceActions,
  type WorkspaceDialog,
} from '@/features/workspaces/workspaceActions'
import {
  DeleteDialog,
  MoveDialog,
  NewFileDialog,
  NewFolderDialog,
  RenameDialog,
  UploadDialog,
} from '@/features/workspaces/WorkspaceDialogs'
import {
  foldersOf,
  parseTreeId,
  treeId,
  workspaceFileLink,
  type ScopedItem,
  type WorkspaceScope,
} from '@/features/workspaces/workspacePaths'
import { WorkspaceTree } from '@/features/workspaces/WorkspaceTree'

type FinalFocus = ComponentProps<typeof AlertDialogContent>['finalFocus']

export const Route = createFileRoute('/p/$project/workspace')({
  staticData: { template: true, editor: true },
  loader: ({ context, params }) =>
    Promise.all([
      context.queryClient.ensureQueryData(workspacesQuery(params.project)),
      context.queryClient.ensureQueryData(fileTypesQuery()),
    ]),
  component: WorkspaceExplorerRoute,
})

function WorkspaceExplorerRoute() {
  const { project } = Route.useParams()
  return <WorkspaceExplorer key={project} project={project} />
}

function WorkspaceExplorer({ project }: { project: string }) {
  const params = useParams({ strict: false })
  const navigate = useNavigate()
  const { data: workspaces } = useSuspenseQuery(workspacesQuery(project))
  const mine = workspaces.find((workspace) => workspace.private)
  const shared = workspaces.find((workspace) => !workspace.private)

  const openFile = params._splat
  const parsedOpen = openFile ? parseTreeId(openFile) : null
  const openTarget =
    parsedOpen && !parsedOpen.folder
      ? parsedOpen
      : undefined

  const [draftFolders, setDraftFolders] = useState<Set<string>>(() => new Set())
  const [expanded, setExpanded] = useState<Set<string>>(() => {
    const ids = new Set<string>(['shared/'])
    if (mine) {
      ids.add('mine/')
    }
    if (openFile) {
      for (const ancestor of foldersOf(openFile)) {
        ids.add(ancestor)
      }
    }
    return ids
  })
  const [current, setCurrent] = useState<ScopedItem | null>(() => parsedOpen)
  const [dialog, setDialog] = useState<WorkspaceDialog | null>(null)
  const [unsavedFile, setUnsavedFile] = useState<string | undefined>()

  const treeRef = useRef<HTMLUListElement>(null)
  const treeHelpers = useRef<{
    checkConflict: (scope: WorkspaceScope, folderPath: string) => string | null
    isServerFolder: (scope: WorkspaceScope, folderPath: string) => boolean
    markRead: (ids: string[]) => void
  } | null>(null)

  const finalFocus: FinalFocus = () =>
    treeRef.current?.querySelector<HTMLElement>('[role="treeitem"][tabindex="0"]') ?? true

  const defaultTarget = useCallback((): { scope: WorkspaceScope; folder: string } => {
    const hasScope = (scope: WorkspaceScope) => (scope === 'mine' ? mine !== undefined : shared !== undefined)
    if (current && hasScope(current.scope)) {
      const idx = current.path.lastIndexOf('/', current.folder ? current.path.length - 2 : current.path.length - 1)
      return {
        scope: current.scope,
        folder: current.folder ? current.path : idx >= 0 ? current.path.slice(0, idx + 1) : '',
      }
    }
    return { scope: mine ? 'mine' : 'shared', folder: '' }
  }, [current, mine, shared])

  const openNew = useCallback(
    (kind: 'new-file' | 'new-folder' | 'upload', scope?: WorkspaceScope, folder?: string) => {
      const fallback = defaultTarget()
      setDialog({
        kind,
        scope: scope ?? fallback.scope,
        folder: folder ?? fallback.folder,
      })
    },
    [defaultTarget],
  )

  const openItemAction = useCallback(
    (kind: 'rename' | 'move' | 'delete', item: ScopedItem, draftOnly = false) => {
      if (item.path === '') {
        return
      }
      setCurrent(item)
      setDialog({ kind, item, draftOnly })
    },
    [],
  )

  const actions = useMemo<WorkspaceActions>(
    () => ({ openNew, openItemAction, setUnsavedFile }),
    [openNew, openItemAction],
  )

  if (!shared) {
    return (
      <Card className="m-8">
        <h2>Shared workspace missing</h2>
        <p className="text-muted">This project has no shared workspace yet.</p>
      </Card>
    )
  }

  const workspaceOf = (scope: WorkspaceScope) => (scope === 'mine' ? mine : shared)

  function reveal(id: string) {
    const ancestors = foldersOf(id)
    setExpanded((before) => new Set([...before, ...ancestors]))
    treeHelpers.current?.markRead(ancestors)
  }

  function handleCreatedFiles(scope: WorkspaceScope, paths: string[]) {
    if (paths.length === 0) {
      return
    }
    const ancestorSet = new Set<string>()
    for (const path of paths) {
      for (const ancestor of foldersOf(treeId(scope, path))) {
        ancestorSet.add(ancestor)
      }
    }
    setDraftFolders((before) => new Set([...before].filter((id) => !ancestorSet.has(id))))
    const first = paths[0]
    const firstId = treeId(scope, first)
    reveal(firstId)
    setCurrent({ scope, path: first, folder: false })
    void navigate(workspaceFileLink(project, scope, first))
  }

  function handleMoved(item: ScopedItem, to: string, draftOnly: boolean) {
    const nextPath = item.folder ? `${to.replace(/\/$/, '')}/` : to
    const fromId = treeId(item.scope, item.path)
    const toId = treeId(item.scope, nextPath)
    if (item.folder) {
      setDraftFolders((before) => {
        const next = new Set<string>()
        for (const id of before) {
          if (id.startsWith(fromId)) {
            next.add(toId + id.slice(fromId.length))
          } else {
            next.add(id)
          }
        }
        if (draftOnly) {
          for (const ancestor of foldersOf(toId)) {
            const prefix = `${item.scope}/`
            if (
              ancestor !== prefix &&
              !treeHelpers.current?.isServerFolder(item.scope, ancestor.slice(prefix.length))
            ) {
              next.add(ancestor)
            }
          }
          next.add(toId)
        }
        return next
      })
    }
    const ancestors = foldersOf(toId)
    setExpanded((before) => {
      const next = new Set([...before, ...ancestors])
      if (item.folder && before.has(fromId)) {
        next.delete(fromId)
        next.add(toId)
      }
      return next
    })
    treeHelpers.current?.markRead(ancestors)
    setCurrent({ scope: item.scope, path: nextPath, folder: item.folder })
    if (openTarget && openTarget.scope === item.scope) {
      const holds = item.folder
        ? openTarget.path.startsWith(item.path)
        : openTarget.path === item.path
      if (holds) {
        const updatedPath = item.folder
          ? nextPath + openTarget.path.slice(item.path.length)
          : nextPath
        void navigate(workspaceFileLink(project, item.scope, updatedPath))
      }
    }
  }

  function handleDeleted(item: ScopedItem) {
    const removedId = treeId(item.scope, item.path)
    if (item.folder) {
      setDraftFolders((before) => new Set([...before].filter((id) => !id.startsWith(removedId))))
    }
    setCurrent(null)
    if (openTarget && openTarget.scope === item.scope) {
      const holds = item.folder
        ? openTarget.path.startsWith(item.path)
        : openTarget.path === item.path
      if (holds) {
        void navigate({ to: '/p/$project/workspace', params: { project }, ignoreBlocker: true })
      }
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
      <MenuContent align="end" className="min-w-44">
        <MenuItem onClick={() => openNew('new-file')}>
          <Icon name="file-new" />
          New file
        </MenuItem>
        <MenuItem onClick={() => openNew('new-folder')}>
          <Icon name="folder-new" />
          New folder
        </MenuItem>
        <MenuItem onClick={() => openNew('upload')}>
          <Icon name="upload" />
          Upload
        </MenuItem>
      </MenuContent>
    </Menu>
  )

  return (
    <WorkspaceActionsContext.Provider value={actions}>
      <Explorer
        name="workspace"
        label="Workspace files"
        title="Workspace"
        actions={createMenu}
        panel={
          <WorkspaceTree
            project={project}
            mine={mine}
            shared={shared}
            openFile={openFile}
            draftFolders={draftFolders}
            expanded={expanded}
            onExpandedChange={setExpanded}
            treeRef={treeRef}
            onRegisterHelpers={(helpers) => {
              treeHelpers.current = helpers
            }}
            onActivateItem={(item) => {
              setCurrent(item)
              if (!item.folder) {
                void navigate(workspaceFileLink(project, item.scope, item.path))
              }
            }}
          />
        }
      >
        <Outlet />
      </Explorer>
      {dialog?.kind === 'new-file' && (
        <NewFileDialog
          project={project}
          mine={mine}
          shared={shared}
          initialScope={dialog.scope}
          initialFolder={dialog.folder}
          finalFocus={finalFocus}
          onClose={() => setDialog(null)}
          onCreated={(scope, path) => handleCreatedFiles(scope, [path])}
        />
      )}
      {dialog?.kind === 'new-folder' && (
        <NewFolderDialog
          hasMine={mine !== undefined}
          initialScope={dialog.scope}
          initialFolder={dialog.folder}
          finalFocus={finalFocus}
          onValidate={(scope, folderPath) =>
            treeHelpers.current?.checkConflict(scope, folderPath) ?? null
          }
          onClose={() => setDialog(null)}
          onCreated={(scope, folderPath) => {
            const fullId = treeId(scope, folderPath)
            const ancestors = foldersOf(fullId)
            setDraftFolders((before) => new Set([...before, ...ancestors, fullId]))
            setExpanded((before) => new Set([...before, ...ancestors, fullId]))
            treeHelpers.current?.markRead(ancestors)
            setCurrent({ scope, path: folderPath, folder: true })
          }}
        />
      )}
      {dialog?.kind === 'upload' && (
        <UploadDialog
          project={project}
          mine={mine}
          shared={shared}
          initialScope={dialog.scope}
          initialFolder={dialog.folder}
          finalFocus={finalFocus}
          onClose={() => setDialog(null)}
          onUploaded={handleCreatedFiles}
        />
      )}
      {dialog?.kind === 'rename' && workspaceOf(dialog.item.scope) && (
        <RenameDialog
          workspace={{ project, id: workspaceOf(dialog.item.scope)!.id }}
          finalFocus={finalFocus}
          item={dialog.item}
          draftOnly={dialog.draftOnly}
          unsavedFile={unsavedFile}
          onValidateDraft={(folderPath) =>
            treeHelpers.current?.checkConflict(dialog.item.scope, folderPath) ?? null
          }
          onClose={() => setDialog(null)}
          onMoved={(to) => handleMoved(dialog.item, to, dialog.draftOnly)}
        />
      )}
      {dialog?.kind === 'move' && workspaceOf(dialog.item.scope) && (
        <MoveDialog
          workspace={{ project, id: workspaceOf(dialog.item.scope)!.id }}
          finalFocus={finalFocus}
          item={dialog.item}
          draftOnly={dialog.draftOnly}
          unsavedFile={unsavedFile}
          onValidateDraft={(folderPath) =>
            treeHelpers.current?.checkConflict(dialog.item.scope, folderPath) ?? null
          }
          onClose={() => setDialog(null)}
          onMoved={(to) => handleMoved(dialog.item, to, dialog.draftOnly)}
        />
      )}
      {dialog?.kind === 'delete' && workspaceOf(dialog.item.scope) && (
        <DeleteDialog
          workspace={{ project, id: workspaceOf(dialog.item.scope)!.id }}
          finalFocus={finalFocus}
          item={dialog.item}
          draftOnly={dialog.draftOnly}
          onClose={() => setDialog(null)}
          onDeleted={() => handleDeleted(dialog.item)}
        />
      )}
    </WorkspaceActionsContext.Provider>
  )
}
