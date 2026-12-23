import { useMutation, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useBlocker } from '@tanstack/react-router'
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { ApiError, type FileType, type Workspace, type WorkspaceFile } from '@/api/client'
import { meQuery } from '@/api/me'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { EditorPage, type SaveState } from '@/components/templates/EditorPage'
import {
  AlertDialog,
  AlertDialogActions,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogTitle,
} from '@/components/ui/AlertDialog'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@/components/ui/Menu'
import {
  fileQuery,
  fileTypesQuery,
  findFileType,
  useReloadFile,
  useSaveFile,
} from '@/features/workspaces/api'
import { EditorFor } from '@/features/workspaces/editors/EditorFor'
import type { CursorPosition } from '@/features/workspaces/editors/types'
import { useWorkspaceExplorer } from '@/features/workspaces/workspaceExplorerContext'
import {
  fileTypeLabel,
  treeId,
  workspaceBreadcrumb,
  workspaceLabel,
  type WorkspaceItem,
} from '@/features/workspaces/workspacePaths'
import { formatDateTime, formatRelativeTime } from '@/lib/format'
import { toast } from '@/lib/toast'

const SAVE_KEYS = /Mac|iPhone|iPad/.test(navigator.userAgent) ? '⌘S' : 'Ctrl+S'

/** The open file, for toolbar actions that need it saved. */
export interface OpenFileState {
  unsaved: boolean
  /** Saves the edits, also those made while it saves. False when they could not be saved, which
   * the editor then shows, or when the file was closed meanwhile. */
  saveEdits: () => Promise<boolean>
}

/**
 * Opens a workspace file in `EditorPage` using the editor named by its file type, with
 * conflict detection (`409` reload/copy flow), cursor tracking, and file actions (`⋯`).
 */
export function WorkspaceFileEditor({
  project,
  workspace,
  path,
  actions: extraActions,
}: {
  project: string
  workspace: Workspace
  path: string
  /** Extra toolbar actions before Save, such as a transformation's Run and Publish. */
  actions?: (file: OpenFileState) => ReactNode
}) {
  const file = useQuery(fileQuery({ project, id: workspace.id }, path))
  const { data: me } = useQuery(meQuery())

  if (file.isPending) {
    return (
      <EditorPage path={workspaceBreadcrumb(project, workspaceLabel(workspace, me), path)} saveState="saved">
        <p className="p-6 text-muted">Opening {path}…</p>
      </EditorPage>
    )
  }
  if (file.isError) {
    return file.error instanceof ApiError && file.error.status === 404 ? (
      <EmptyState title="File not found" className="m-8">
        There is no file <code>{path}</code> in this workspace.
      </EmptyState>
    ) : (
      <div className="p-6">
        <ErrorMessage error={file.error} />
      </div>
    )
  }
  return (
    <OpenFile
      project={project}
      workspace={workspace}
      opened={file.data}
      extraActions={extraActions}
    />
  )
}

/** A component of its own, as `saveEdits` may not be passed to a function while rendering. */
function ExtraActions({
  render,
  ...file
}: OpenFileState & { render: (file: OpenFileState) => ReactNode }) {
  return render(file)
}

function editorName(editor: WorkspaceFile['updated_by']): string | null {
  return editor ? (editor.display_name ?? editor.name ?? editor.email) : null
}

interface Edits {
  /** The revision edited from: the one opened, then each one saved. */
  base: WorkspaceFile
  /** The editor's content once edited; null while it is what `base` holds. */
  draft: string | null
}

function isUnsaved({ base, draft }: Edits): boolean {
  return draft !== null && draft !== base.content
}

function OpenFile({
  project,
  workspace,
  opened,
  extraActions,
}: {
  project: string
  workspace: Workspace
  opened: WorkspaceFile
  extraActions?: (file: OpenFileState) => ReactNode
}) {
  const { data: types } = useSuspenseQuery(fileTypesQuery())
  const { data: me } = useQuery(meQuery())
  const explorer = useWorkspaceExplorer()
  const [edits, setEdits] = useState<Edits>({ base: opened, draft: null })
  const { base, draft } = edits
  // The same, for a save that goes on while the person types.
  const latest = useRef(edits)
  const saving = useRef<Promise<boolean> | null>(null)
  const closed = useRef(false)
  // Starts the editor over on a reload.
  const [generation, setGeneration] = useState(0)
  const [conflict, setConflict] = useState(false)
  const [cursor, setCursor] = useState<CursorPosition>({ line: 1, column: 1 })
  const ref = { project, id: workspace.id }
  const save = useSaveFile(ref)
  const reloadFile = useReloadFile(ref)
  const reload = useMutation({
    mutationFn: () => reloadFile(base.path),
    onSuccess: (file) => {
      change({ base: file, draft: null })
      setConflict(false)
      setGeneration((count) => count + 1)
      save.reset()
    },
  })
  const unsaved = isUnsaved(edits)
  const fileId = treeId(workspace.id, base.path)

  useEffect(() => {
    explorer.reportUnsaved(fileId, unsaved)
    return () => explorer.reportUnsaved(fileId, false)
  }, [explorer, fileId, unsaved])

  const blocker = useBlocker({
    shouldBlockFn: () => unsaved,
    enableBeforeUnload: unsaved,
    withResolver: true,
  })

  useEffect(() => {
    closed.current = false
    return () => {
      closed.current = true
    }
  }, [])

  function change(changed: Partial<Edits>) {
    latest.current = { ...latest.current, ...changed }
    setEdits(latest.current)
  }

  /** Saves the edits made so far, unless a save goes on already. Says whether it went well. */
  function onSave(): Promise<boolean> {
    if (saving.current) {
      return saving.current
    }
    const { base, draft: content } = latest.current
    if (content === null || !isUnsaved(latest.current)) {
      return Promise.resolve(true)
    }
    saving.current = save
      .mutateAsync({ path: base.path, content, revision: base.revision })
      .then(
        (saved) => {
          const { draft: now } = latest.current
          change({ base: saved, draft: now === content ? null : now })
          setConflict(false)
          return true
        },
        (error: unknown) => {
          setConflict(error instanceof ApiError && error.status === 409)
          return false
        },
      )
      .finally(() => {
        saving.current = null
      })
    return saving.current
  }

  async function saveEdits(): Promise<boolean> {
    do {
      if (!(await onSave())) {
        return false
      }
    } while (isUnsaved(latest.current) && !closed.current)
    return !closed.current
  }

  function onKeyDown(event: KeyboardEvent) {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
      event.preventDefault()
      void onSave()
    }
  }

  async function copyDraft() {
    try {
      await navigator.clipboard.writeText(draft ?? base.content)
      toast.add({ title: 'Copied your version.' })
    } catch {
      toast.add({
        type: 'error',
        title: 'Could not copy your version. Select it in the editor and copy it there.',
      })
    }
  }

  const fileType: FileType = findFileType(types, base.file_type) ?? {
    extension: base.file_type,
    media_type: 'text/plain',
    editor: 'plain',
    language: null,
  }
  const saveState: SaveState = save.isPending ? 'saving' : unsaved ? 'unsaved' : 'saved'
  const item: WorkspaceItem = { workspace: workspace.id, path: base.path, folder: false }
  const who = editorName(base.updated_by)

  const statusText = (
    <>
      {fileTypeLabel(fileType)} · edited {who ? `by ${who} ` : ''}
      <time dateTime={base.updated_at} title={formatDateTime(base.updated_at)}>
        {formatRelativeTime(base.updated_at)}
      </time>
    </>
  )
  const cursorText = cursor.cell
    ? `Cell ${cursor.cell} · Line ${cursor.line}, column ${cursor.column}`
    : `Line ${cursor.line}, column ${cursor.column}`

  return (
    <div className="h-full min-h-0" onKeyDown={onKeyDown}>
      <h1 className="sr-only">{base.path}</h1>
      <EditorPage
        path={workspaceBreadcrumb(project, workspaceLabel(workspace, me), base.path)}
        saveState={saveState}
        actions={
          <>
            {extraActions && (
              <ExtraActions render={extraActions} unsaved={unsaved} saveEdits={saveEdits} />
            )}
            <div className="flex items-center gap-2">
              <Button
                type="button"
                size="sm"
                disabled={!unsaved || save.isPending}
                onClick={() => void onSave()}
                title={`Save (${SAVE_KEYS})`}
                aria-keyshortcuts="Control+S Meta+S"
              >
                <Icon name="save" />
                Save
              </Button>
              <kbd className="text-xs text-muted">{SAVE_KEYS}</kbd>
              <Menu>
                <MenuTrigger
                  render={
                    <Button
                      type="button"
                      variant="quiet"
                      size="sm"
                      iconOnly
                      aria-label="File actions"
                      className="size-7 border-transparent text-muted hover:text-text"
                    />
                  }
                >
                  <Icon name="more" />
                </MenuTrigger>
                <MenuContent
                  align="end"
                  className="min-w-44"
                  finalFocus={() => !explorer.isEditingInline()}
                >
                  <MenuItem onClick={() => explorer.startRename(item)}>
                    <Icon name="rename" />
                    Rename
                  </MenuItem>
                  <MenuItem onClick={() => explorer.openMove(item)}>
                    <Icon name="folder" />
                    Move
                  </MenuItem>
                  <MenuSeparator />
                  <MenuItem
                    className="text-danger data-[highlighted]:text-danger"
                    onClick={() => explorer.openDelete(item)}
                  >
                    <Icon name="delete" />
                    Delete
                  </MenuItem>
                </MenuContent>
              </Menu>
            </div>
          </>
        }
        status={statusText}
        statusEnd={cursorText}
      >
        <div className="flex h-full min-h-0 flex-col">
          {(conflict || save.error) && (
            <div className="border-b border-border px-6 py-3 max-md:px-4">
              {conflict ? (
                <Banner tone="warn" className="mb-0">
                  <p>
                    <strong>Not saved: someone saved this file after you opened it.</strong> Reload
                    to edit their version; your changes are dropped, so copy what you want to keep
                    first.
                  </p>
                  <div className="flex gap-2">
                    <Button type="button" variant="quiet" onClick={() => void copyDraft()}>
                      <Icon name="copy" />
                      Copy my version
                    </Button>
                    <Button type="button" disabled={reload.isPending} onClick={() => reload.mutate()}>
                      <Icon name="refresh" />
                      {reload.isPending ? 'Reloading…' : 'Reload'}
                    </Button>
                  </div>
                  <ErrorMessage error={reload.error} />
                </Banner>
              ) : (
                <ErrorMessage error={save.error} />
              )}
            </div>
          )}
          <div className="min-h-0 flex-1 overflow-auto">
            <EditorFor
              key={generation}
              initial={base.content}
              fileType={fileType}
              label={base.path}
              onChange={(content) => change({ draft: content })}
              onCursorChange={setCursor}
            />
          </div>
        </div>
      </EditorPage>
      {blocker.status === 'blocked' && (
        <AlertDialog open onOpenChange={(open) => !open && blocker.reset()}>
          <AlertDialogContent>
            <AlertDialogTitle>Leave without saving?</AlertDialogTitle>
            <AlertDialogDescription>
              Your changes to <code>{base.path}</code> are not saved. Leaving drops them.
            </AlertDialogDescription>
            <AlertDialogActions>
              <Button type="button" variant="quiet" autoFocus onClick={blocker.reset}>
                Stay
              </Button>
              <Button type="button" variant="danger" onClick={blocker.proceed}>
                Leave
              </Button>
            </AlertDialogActions>
          </AlertDialogContent>
        </AlertDialog>
      )}
    </div>
  )
}
