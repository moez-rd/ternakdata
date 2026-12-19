import { useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Outlet, useNavigate, useParams } from '@tanstack/react-router'
import { useCallback, useMemo, useRef, useState, type ComponentProps } from 'react'
import { Icon } from '@/components/Icon'
import { Explorer } from '@/components/templates/Explorer'
import { AlertDialogContent } from '@/components/ui/AlertDialog'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@/components/ui/Menu'
import { Tooltip } from '@/components/ui/Tooltip'
import {
  createWorkspaceFile,
  fileTypesQuery,
  folderQuery,
  moveWorkspaceItem,
  workspacesQuery,
} from '@/features/workspaces/api'
import {
  WorkspaceActionsContext,
  type WorkspaceActions,
  type WorkspaceDialog,
  type WorkspaceInlineAction,
} from '@/features/workspaces/workspaceActions'
import { DeleteDialog, MoveDialog, UploadDialog } from '@/features/workspaces/WorkspaceDialogs'
import {
  baseName,
  checkNameInput,
  emptyNotebookContent,
  fileIcon,
  foldersOf,
  newFileLabel,
  parentOf,
  parseTreeId,
  treeId,
  workspaceFileLink,
  type ScopedItem,
  type WorkspaceScope,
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
  return <WorkspaceExplorer key={project} project={project} />
}

function nextUntitledName(taken: Set<string>, stem: string, extension = ''): string {
  const first = `${stem}${extension}`
  if (!taken.has(first)) {
    return first
  }
  for (let index = 2; ; index++) {
    const candidate = `${stem}_${index}${extension}`
    if (!taken.has(candidate)) {
      return candidate
    }
  }
}

function WorkspaceExplorer({ project }: { project: string }) {
  const params = useParams({ strict: false })
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { data: workspaces } = useSuspenseQuery(workspacesQuery(project))
  const { data: types } = useSuspenseQuery(fileTypesQuery())
  const mine = workspaces.find((workspace) => workspace.private)
  const shared = workspaces.find((workspace) => !workspace.private)

  const openFile = params._splat
  const parsedOpen = openFile ? parseTreeId(openFile) : null
  const openTarget = parsedOpen && !parsedOpen.folder ? parsedOpen : undefined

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
  const [inlineAction, setInlineAction] = useState<WorkspaceInlineAction | null>(null)
  const [inlineError, setInlineError] = useState<{ message: string; tick: number } | null>(null)
  const [inlineSubmitting, setInlineSubmitting] = useState(false)
  const [explorerOpenSignal, setExplorerOpenSignal] = useState(0)

  const treeRef = useRef<HTMLUListElement>(null)
  const inlineActionRef = useRef<WorkspaceInlineAction | null>(null)
  const submittingRef = useRef(false)
  const treeHelpers = useRef<{
    checkConflict: (scope: WorkspaceScope, folderPath: string) => string | null
    isServerFolder: (scope: WorkspaceScope, folderPath: string) => boolean
    markRead: (ids: string[]) => void
  } | null>(null)

  const finalFocus: FinalFocus = () =>
    treeRef.current?.querySelector<HTMLElement>('[role="treeitem"][tabindex="0"]') ?? true

  const setErrorMessage = useCallback((message: string) => {
    setInlineError((prev) => ({ message, tick: (prev?.tick ?? 0) + 1 }))
  }, [])

  const clearInlineError = useCallback(() => {
    setInlineError(null)
  }, [])

  const clearInline = useCallback(() => {
    inlineActionRef.current = null
    setInlineAction(null)
    setInlineError(null)
  }, [])

  const workspaceOf = useCallback(
    (scope: WorkspaceScope) => (scope === 'mine' ? mine : shared),
    [mine, shared],
  )

  const defaultTarget = useCallback((): { scope: WorkspaceScope; folder: string } => {
    const hasScope = (scope: WorkspaceScope) =>
      scope === 'mine' ? mine !== undefined : shared !== undefined
    if (current && hasScope(current.scope)) {
      const idx = current.path.lastIndexOf(
        '/',
        current.folder ? current.path.length - 2 : current.path.length - 1,
      )
      return {
        scope: current.scope,
        folder: current.folder ? current.path : idx >= 0 ? current.path.slice(0, idx + 1) : '',
      }
    }
    return { scope: mine ? 'mine' : 'shared', folder: '' }
  }, [current, mine, shared])

  const takenNamesIn = useCallback(
    (scope: WorkspaceScope, folder: string): Set<string> => {
      const taken = new Set<string>()
      const targetWorkspace = workspaceOf(scope)
      if (targetWorkspace) {
        const cached = queryClient.getQueryData(
          folderQuery({ project, id: targetWorkspace.id }, folder).queryKey,
        )
        for (const entry of cached?.entries ?? []) {
          taken.add(entry.folder ? entry.name.replace(/\/$/, '') : entry.name)
        }
      }
      const parentId = treeId(scope, folder)
      for (const draftId of draftFolders) {
        const parsed = parseTreeId(draftId)
        if (!parsed || parsed.scope !== scope || parsed.path === '') {
          continue
        }
        if (parentOf(draftId) === parentId) {
          taken.add(parsed.path.slice(folder.length).replace(/\/$/, ''))
        }
      }
      return taken
    },
    [draftFolders, project, queryClient, workspaceOf],
  )

  const reveal = useCallback((id: string) => {
    const ancestors = foldersOf(id)
    setExpanded((before) => new Set([...before, ...ancestors]))
    treeHelpers.current?.markRead(ancestors)
  }, [])

  const revealFolder = useCallback((scope: WorkspaceScope, folder: string) => {
    const targetId = treeId(scope, folder)
    const ids = [...foldersOf(targetId), targetId]
    setExpanded((before) => new Set([...before, ...ids]))
    treeHelpers.current?.markRead(ids)
  }, [])

  const handleCreatedFiles = useCallback(
    (scope: WorkspaceScope, paths: string[]) => {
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
    },
    [navigate, project, reveal],
  )

  const handleMoved = useCallback(
    (item: ScopedItem, to: string, draftOnly: boolean) => {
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
    },
    [navigate, openTarget, project],
  )

  const startNewFile = useCallback(
    (extension: string, scope?: WorkspaceScope, folder?: string) => {
      const fallback = defaultTarget()
      const targetScope = scope ?? fallback.scope
      const targetFolder = folder ?? fallback.folder
      if (!workspaceOf(targetScope)) {
        return
      }
      const initialName = nextUntitledName(
        takenNamesIn(targetScope, targetFolder),
        'untitled',
        extension,
      )
      revealFolder(targetScope, targetFolder)
      setExplorerOpenSignal((count) => count + 1)
      setInlineError(null)
      const nextAction: WorkspaceInlineAction = {
        kind: 'new-file',
        scope: targetScope,
        folder: targetFolder,
        extension,
        initialName,
      }
      inlineActionRef.current = nextAction
      setInlineAction(nextAction)
    },
    [defaultTarget, revealFolder, takenNamesIn, workspaceOf],
  )

  const startNewFolder = useCallback(
    (scope?: WorkspaceScope, folder?: string) => {
      const fallback = defaultTarget()
      const targetScope = scope ?? fallback.scope
      const targetFolder = folder ?? fallback.folder
      if (!workspaceOf(targetScope)) {
        return
      }
      const initialName = nextUntitledName(takenNamesIn(targetScope, targetFolder), 'new_folder')
      revealFolder(targetScope, targetFolder)
      setExplorerOpenSignal((count) => count + 1)
      setInlineError(null)
      const nextAction: WorkspaceInlineAction = {
        kind: 'new-folder',
        scope: targetScope,
        folder: targetFolder,
        initialName,
      }
      inlineActionRef.current = nextAction
      setInlineAction(nextAction)
    },
    [defaultTarget, revealFolder, takenNamesIn, workspaceOf],
  )

  const startRename = useCallback(
    (item: ScopedItem, draftOnly = false) => {
      if (item.path === '') {
        return
      }
      const itemId = treeId(item.scope, item.path)
      const holdsUnsaved =
        unsavedFile !== undefined &&
        (item.folder ? unsavedFile.startsWith(itemId) : unsavedFile === itemId)
      if (holdsUnsaved) {
        toast.add({
          type: 'error',
          title: 'Save changes first',
          description: `Save ${unsavedFile} before renaming.`,
        })
        return
      }
      reveal(itemId)
      setExplorerOpenSignal((count) => count + 1)
      setCurrent(item)
      setInlineError(null)
      const nextAction: WorkspaceInlineAction = { kind: 'rename', item, draftOnly }
      inlineActionRef.current = nextAction
      setInlineAction(nextAction)
    },
    [reveal, unsavedFile],
  )

  const openUpload = useCallback(
    (scope?: WorkspaceScope, folder?: string) => {
      const fallback = defaultTarget()
      setDialog({
        kind: 'upload',
        scope: scope ?? fallback.scope,
        folder: folder ?? fallback.folder,
      })
    },
    [defaultTarget],
  )

  const openItemAction = useCallback(
    (kind: 'move' | 'delete', item: ScopedItem, draftOnly = false) => {
      if (item.path === '') {
        return
      }
      setCurrent(item)
      setDialog({ kind, item, draftOnly })
    },
    [],
  )

  const submitInline = useCallback(
    (rawValue: string) => {
      if (submittingRef.current) {
        return
      }
      const action = inlineActionRef.current
      if (!action) {
        return
      }
      const trimmed = rawValue.trim()

      if (action.kind === 'new-file') {
        if (!trimmed) {
          clearInline()
          return
        }
        const checked = checkNameInput(trimmed)
        if ('error' in checked) {
          setErrorMessage(checked.error)
          return
        }
        const matchesKnownExt = types.some((type) =>
          checked.name.toLowerCase().endsWith(type.extension.toLowerCase()),
        )
        const finalName = matchesKnownExt ? checked.name : `${checked.name}${action.extension}`
        const targetWorkspace = workspaceOf(action.scope)
        if (!targetWorkspace) {
          clearInline()
          return
        }
        const content = finalName.toLowerCase().endsWith('.ipynb') ? emptyNotebookContent() : ''
        const ref = { project, id: targetWorkspace.id }
        submittingRef.current = true
        setInlineSubmitting(true)
        void (async () => {
          try {
            const created = await createWorkspaceFile(ref, `${action.folder}${finalName}`, content)
            await queryClient.invalidateQueries({
              queryKey: ['projects', project, 'workspaces', targetWorkspace.id, 'folders'],
            })
            clearInline()
            handleCreatedFiles(action.scope, [created.path])
          } catch (error) {
            setErrorMessage(error instanceof Error ? error.message : 'Could not create file.')
          } finally {
            submittingRef.current = false
            setInlineSubmitting(false)
          }
        })()
        return
      }

      if (action.kind === 'new-folder') {
        if (!trimmed) {
          clearInline()
          return
        }
        const checked = checkNameInput(trimmed)
        if ('error' in checked) {
          setErrorMessage(checked.error)
          return
        }
        const folderPath = `${action.folder}${checked.name}/`
        const conflict = treeHelpers.current?.checkConflict(action.scope, folderPath)
        if (conflict) {
          setErrorMessage(conflict)
          return
        }
        const fullId = treeId(action.scope, folderPath)
        const ancestors = foldersOf(fullId)
        setDraftFolders((before) => new Set([...before, ...ancestors, fullId]))
        setExpanded((before) => new Set([...before, ...ancestors, fullId]))
        treeHelpers.current?.markRead(ancestors)
        setCurrent({ scope: action.scope, path: folderPath, folder: true })
        clearInline()
        return
      }

      // action.kind === 'rename'
      const currentName = baseName(action.item.path)
      if (!trimmed || trimmed === currentName) {
        clearInline()
        return
      }
      const checked = checkNameInput(trimmed)
      if ('error' in checked) {
        setErrorMessage(checked.error)
        return
      }
      let finalName = checked.name
      if (!action.item.folder) {
        const origDot = currentName.lastIndexOf('.')
        const origExt = origDot > 0 ? currentName.slice(origDot) : ''
        if (origExt && !checked.name.includes('.')) {
          finalName = `${checked.name}${origExt}`
        }
      }
      if (finalName === currentName) {
        clearInline()
        return
      }
      const from = action.item.path.replace(/\/$/, '')
      const to = `${parentOf(action.item.path)}${finalName}`
      if (action.draftOnly) {
        const conflict = treeHelpers.current?.checkConflict(action.item.scope, `${to}/`)
        if (conflict) {
          setErrorMessage(conflict)
          return
        }
        clearInline()
        toast.add({ title: `Renamed ${from} to ${to}.` })
        handleMoved(action.item, to, true)
        return
      }
      const targetWorkspace = workspaceOf(action.item.scope)
      if (!targetWorkspace) {
        clearInline()
        return
      }
      const ref = { project, id: targetWorkspace.id }
      submittingRef.current = true
      setInlineSubmitting(true)
      void (async () => {
        try {
          await moveWorkspaceItem(ref, from, to, action.item.folder)
          await queryClient.invalidateQueries({
            queryKey: ['projects', project, 'workspaces', targetWorkspace.id, 'folders'],
          })
          clearInline()
          toast.add({ title: `Renamed ${from} to ${to}.` })
          handleMoved(action.item, to, false)
        } catch (error) {
          setErrorMessage(error instanceof Error ? error.message : 'Could not rename.')
        } finally {
          submittingRef.current = false
          setInlineSubmitting(false)
        }
      })()
    },
    [clearInline, handleCreatedFiles, handleMoved, project, queryClient, setErrorMessage, types, workspaceOf],
  )

  const actions = useMemo<WorkspaceActions>(
    () => ({
      startNewFile,
      startNewFolder,
      startRename,
      openUpload,
      openItemAction,
      setUnsavedFile,
    }),
    [startNewFile, startNewFolder, startRename, openUpload, openItemAction],
  )

  if (!shared) {
    return (
      <Card className="m-8">
        <h2>Shared workspace missing</h2>
        <p className="text-muted">This project has no shared workspace yet.</p>
      </Card>
    )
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
      <MenuContent
        align="end"
        className="min-w-44"
        finalFocus={() => (inlineActionRef.current ? false : true)}
      >
        {types.map((type) => (
          <MenuItem key={type.extension} onClick={() => startNewFile(type.extension)}>
            <Icon name={fileIcon(type.extension)} />
            {newFileLabel(type)}
          </MenuItem>
        ))}
        <MenuSeparator />
        <MenuItem onClick={() => startNewFolder()}>
          <Icon name="folder-new" />
          New folder
        </MenuItem>
        <MenuItem onClick={() => openUpload()}>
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
        openSignal={explorerOpenSignal}
        panel={
          <WorkspaceTree
            project={project}
            mine={mine}
            shared={shared}
            openFile={openFile}
            draftFolders={draftFolders}
            expanded={expanded}
            onExpandedChange={setExpanded}
            inlineAction={inlineAction}
            inlineError={inlineError}
            inlineSubmitting={inlineSubmitting}
            onSubmitInline={submitInline}
            onCancelInline={clearInline}
            onClearInlineError={clearInlineError}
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
