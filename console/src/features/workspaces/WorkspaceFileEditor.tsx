import { useMutation, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useBlocker } from '@tanstack/react-router'
import { useEffect, useState, type KeyboardEvent } from 'react'
import { ApiError, type FileType, type WorkspaceFile } from '@/api/client'
import {
  fileQuery,
  fileTypesQuery,
  findFileType,
  useReloadFile,
  useSaveFile,
  type WorkspaceRef,
} from '@/features/workspaces/api'
import { EditorFor } from '@/features/workspaces/editors/EditorFor'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import {
  AlertDialog,
  AlertDialogActions,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogTitle,
} from '@/components/ui/AlertDialog'
import { Button } from '@/components/ui/Button'
import { Banner } from '@/components/ui/Banner'
import { toast } from '@/lib/toast'

/**
 * Opens a workspace file in the editor its file type names, and saves it over the revision
 * it was opened at: a newer one is a conflict, never overwritten.
 */
export function WorkspaceFileEditor({
  workspace,
  path,
  onUnsavedChange,
}: {
  workspace: WorkspaceRef
  path: string
  /** Told whether the file has changes not saved yet. */
  onUnsavedChange: (unsaved: boolean) => void
}) {
  const file = useQuery(fileQuery(workspace, path))

  if (file.isPending) {
    return <p className="text-muted">Opening {path}…</p>
  }
  if (file.isError) {
    return file.error instanceof ApiError && file.error.status === 404 ? (
      <p className="text-muted">
        There is no file <code>{path}</code> in this workspace.
      </p>
    ) : (
      <ErrorMessage error={file.error} />
    )
  }
  return <OpenFile workspace={workspace} opened={file.data} onUnsavedChange={onUnsavedChange} />
}

function OpenFile({
  workspace,
  opened,
  onUnsavedChange,
}: {
  workspace: WorkspaceRef
  opened: WorkspaceFile
  onUnsavedChange: (unsaved: boolean) => void
}) {
  const { data: types } = useSuspenseQuery(fileTypesQuery())
  // The revision edited from: the one opened, then each one saved.
  const [base, setBase] = useState(opened)
  // The editor's content once edited; null while it is what `base` holds.
  const [draft, setDraft] = useState<string | null>(null)
  // Starts the editor over, on a reload.
  const [generation, setGeneration] = useState(0)
  const [conflict, setConflict] = useState(false)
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

  useEffect(() => onUnsavedChange(unsaved), [unsaved, onUnsavedChange])
  useEffect(() => () => onUnsavedChange(false), [onUnsavedChange])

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
          // What was typed while saving stays unsaved.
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

  return (
    <div className="flex min-h-0 flex-col" onKeyDown={onKeyDown}>
      <div className="mb-2 flex flex-wrap items-center gap-3">
        <code className="min-w-0 truncate font-semibold">{base.path}</code>
        <span className="text-sm text-muted" aria-live="polite">
          {save.isPending ? 'Saving…' : unsaved ? 'Unsaved changes' : `Revision ${base.revision}`}
        </span>
        <Button
          type="button"
          className="ml-auto"
          disabled={!unsaved || save.isPending}
          onClick={onSave}
          title="Save (Ctrl+S)"
          aria-keyshortcuts="Control+S Meta+S"
        >
          <Icon name="save" />
          Save
        </Button>
      </div>
      {conflict ? (
        <Banner tone="warn">
          <p>
            <strong>Not saved: someone saved this file after you opened it.</strong> Reload to
            edit their version; your changes are dropped, so copy what you want to keep first.
          </p>
          <div className="flex gap-2">
            <Button type="button" variant="quiet" onClick={copyDraft}>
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
      <div className="min-h-0 flex-1 overflow-auto">
        <EditorFor
          key={generation}
          initial={base.content}
          fileType={fileType}
          label={base.path}
          onChange={setDraft}
        />
      </div>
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
