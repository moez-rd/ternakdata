import { useMutation, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useBlocker } from '@tanstack/react-router'
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { ApiError, type FileType, type WorkspaceFile } from '@/api/client'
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
  type WorkspaceRef,
} from '@/features/workspaces/api'
import { EditorFor } from '@/features/workspaces/editors/EditorFor'
import type { CursorPosition } from '@/features/workspaces/editors/types'
import { useWorkspaceActions } from '@/features/workspaces/workspaceActions'
import {
  fileTypeLabel,
  treeId,
  workspaceBreadcrumb,
  type ScopedItem,
  type WorkspaceScope,
} from '@/features/workspaces/workspacePaths'
import { formatDateTime, formatRelativeTime } from '@/lib/format'
import { toast } from '@/lib/toast'

const SAVE_KEYS = /Mac|iPhone|iPad/.test(navigator.userAgent) ? '⌘S' : 'Ctrl+S'

/**
 * Opens a workspace file in `EditorPage` using the editor named by its file type, with
 * conflict detection (`409` reload/copy flow), cursor tracking, and file actions (`⋯`).
 */
export function WorkspaceFileEditor({
  project,
  workspace,
  scope,
  path,
  actions: extraActions,
}: {
  project: string
  workspace: WorkspaceRef
  scope: WorkspaceScope
  path: string
  /** Extra toolbar actions before Save, such as a transformation's Run and Publish. */
  actions?: ReactNode
}) {
  const file = useQuery(fileQuery(workspace, path))
  const { data: me } = useQuery(meQuery())

  if (file.isPending) {
    return (
      <EditorPage path={workspaceBreadcrumb(project, scope, path, me)} saveState="saved">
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
      scope={scope}
      opened={file.data}
      extraActions={extraActions}
    />
  )
}

function editorName(editor: WorkspaceFile['updated_by']): string | null {
  return editor ? (editor.display_name ?? editor.name ?? editor.email) : null
}

function OpenFile({
  project,
  workspace,
  scope,
  opened,
  extraActions,
}: {
  project: string
  workspace: WorkspaceRef
  scope: WorkspaceScope
  opened: WorkspaceFile
  extraActions?: ReactNode
}) {
  const { data: types } = useSuspenseQuery(fileTypesQuery())
  const { data: me } = useQuery(meQuery())
  const actions = useWorkspaceActions()
  // The revision edited from: the one opened, then each one saved.
  const [base, setBase] = useState(opened)
  // The editor's content once edited; null while it is what `base` holds.
  const [draft, setDraft] = useState<string | null>(null)
  // Starts the editor over on a reload.
  const [generation, setGeneration] = useState(0)
  const [conflict, setConflict] = useState(false)
  const [cursor, setCursor] = useState<CursorPosition>({ line: 1, column: 1 })
  const startingRename = useRef(false)
  const save = useSaveFile(workspace)
  const reloadFile = useReloadFile(workspace)
  const reload = useMutation({
    mutationFn: () => reloadFile(base.path),
    onSuccess: (latest) => {
      setBase(latest)
      setDraft(null)
      setConflict(false)
      setGeneration((count) => count + 1)
      save.reset()
    },
  })
  const unsaved = draft !== null && draft !== base.content
  const fileId = treeId(scope, base.path)

  useEffect(() => {
    actions.setUnsavedFile(unsaved ? fileId : undefined)
  }, [actions, fileId, unsaved])

  useEffect(() => () => actions.setUnsavedFile(undefined), [actions])

  const blocker = useBlocker({
    shouldBlockFn: () => unsaved,
    enableBeforeUnload: unsaved,
    withResolver: true,
  })

  function onSave() {
    if (draft === null || !unsaved || save.isPending) {
      return
    }
    const content = draft
    save.mutate(
      { path: base.path, content, revision: base.revision },
      {
        onSuccess: (saved) => {
          setBase(saved)
          setDraft((now) => (now === content ? null : now))
          setConflict(false)
        },
        onError: (error) => setConflict(error instanceof ApiError && error.status === 409),
      },
    )
  }

  function onKeyDown(event: KeyboardEvent) {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
      event.preventDefault()
      onSave()
    }
  }

  async function copyDraft() {
    await navigator.clipboard.writeText(draft ?? base.content)
    toast.add({ title: 'Copied your version.' })
  }

  const fileType: FileType = findFileType(types, base.file_type) ?? {
    extension: base.file_type,
    media_type: 'text/plain',
    editor: 'plain',
    language: null,
  }
  const saveState: SaveState = save.isPending ? 'saving' : unsaved ? 'unsaved' : 'saved'
  const item: ScopedItem = { scope, path: base.path, folder: false }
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
        path={workspaceBreadcrumb(project, scope, base.path, me)}
        saveState={saveState}
        actions={
          <>
            {extraActions}
            <Button
              type="button"
              size="sm"
              disabled={!unsaved || save.isPending}
              onClick={onSave}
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
                finalFocus={() => {
                  if (startingRename.current) {
                    startingRename.current = false
                    return false
                  }
                  return true
                }}
              >
                <MenuItem
                  onClick={() => {
                    startingRename.current = true
                    actions.startRename(item, false)
                  }}
                >
                  <Icon name="rename" />
                  Rename
                </MenuItem>
                <MenuItem onClick={() => actions.openItemAction('move', item, false)}>
                  <Icon name="folder" />
                  Move
                </MenuItem>
                <MenuSeparator />
                <MenuItem
                  className="text-danger data-[highlighted]:text-danger"
                  onClick={() => actions.openItemAction('delete', item, false)}
                >
                  <Icon name="delete" />
                  Delete
                </MenuItem>
              </MenuContent>
            </Menu>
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
              onChange={setDraft}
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
