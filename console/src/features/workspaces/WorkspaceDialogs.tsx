import { useMutation, useSuspenseQuery } from '@tanstack/react-query'
import { useState, type ComponentProps, type FormEvent } from 'react'
import type { Workspace } from '@/api/client'
import { DialogForm } from '@/components/DialogForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import {
  AlertDialog,
  AlertDialogActions,
  AlertDialogClose,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogTitle,
} from '@/components/ui/AlertDialog'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Dialog, DialogActions, DialogClose, DialogContent } from '@/components/ui/Dialog'
import { Field, FieldDescription, FieldInput, FieldLabel } from '@/components/ui/Field'
import { Select } from '@/components/ui/Select'
import {
  createWorkspaceFile,
  fileTypesQuery,
  useCreateFile,
  useDelete,
  useMove,
  useRefreshFolders,
  type WorkspaceRef,
} from '@/features/workspaces/api'
import {
  baseName,
  checkFolderInput,
  checkNameInput,
  checkOptionalFolderInput,
  parentOf,
  treeId,
  type ScopedItem,
  type WorkspaceScope,
} from '@/features/workspaces/workspacePaths'
import { formatBytes } from '@/lib/format'
import { toast } from '@/lib/toast'

type FinalFocus = ComponentProps<typeof AlertDialogContent>['finalFocus']

// Client guard before reading a file into memory; the control plane enforces WORKSPACE_MAX_FILE_SIZE.
const CLIENT_MAX_UPLOAD_BYTES = 10 * 1024 * 1024

function WorkspaceField({
  scope,
  hasMine,
  onChange,
}: {
  scope: WorkspaceScope
  hasMine: boolean
  onChange: (scope: WorkspaceScope) => void
}) {
  if (!hasMine) {
    return null
  }
  return (
    <Field>
      <FieldLabel>Workspace</FieldLabel>
      <Select
        aria-label="Workspace"
        value={scope}
        onValueChange={onChange}
        options={[
          { value: 'mine', label: 'Mine' },
          { value: 'shared', label: 'Shared' },
        ]}
      />
    </Field>
  )
}

export function NewFileDialog({
  project,
  mine,
  shared,
  initialScope,
  initialFolder,
  finalFocus,
  onClose,
  onCreated,
}: {
  project: string
  mine: Workspace | undefined
  shared: Workspace
  initialScope: WorkspaceScope
  initialFolder: string
  finalFocus?: FinalFocus
  onClose: () => void
  onCreated: (scope: WorkspaceScope, path: string) => void
}) {
  const { data: types } = useSuspenseQuery(fileTypesQuery())
  const [scope, setScope] = useState<WorkspaceScope>(
    initialScope === 'mine' && mine ? 'mine' : 'shared',
  )
  const [path, setPath] = useState(initialFolder)
  const target = scope === 'mine' && mine ? mine : shared
  const create = useCreateFile({ project, id: target.id })

  function onScopeChange(next: WorkspaceScope) {
    setScope(next)
    if (path === initialFolder) {
      setPath('')
    }
    create.reset()
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent title="New file" finalFocus={finalFocus}>
        <DialogForm
          submit="Create file"
          pending="Creating…"
          isPending={create.isPending}
          error={create.error}
          onSubmit={() =>
            create.mutate(
              { path },
              {
                onSuccess: (file) => {
                  onClose()
                  onCreated(scope, file.path)
                },
              },
            )
          }
        >
          <WorkspaceField scope={scope} hasMine={mine !== undefined} onChange={onScopeChange} />
          <Field>
            <FieldLabel>Path</FieldLabel>
            <FieldInput
              required
              autoFocus
              autoComplete="off"
              spellCheck={false}
              value={path}
              onChange={(event) => setPath(event.target.value)}
            />
            <FieldDescription>
              Its extension sets its type: {types.map((type) => type.extension).join(', ')}. A path
              such as <code>reports/daily.sql</code> makes its folders too.
            </FieldDescription>
          </Field>
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}

export function NewFolderDialog({
  hasMine,
  initialScope,
  initialFolder,
  finalFocus,
  onValidate,
  onClose,
  onCreated,
}: {
  hasMine: boolean
  initialScope: WorkspaceScope
  initialFolder: string
  finalFocus?: FinalFocus
  onValidate: (scope: WorkspaceScope, folderPath: string) => string | null
  onClose: () => void
  onCreated: (scope: WorkspaceScope, folderPath: string) => void
}) {
  const [scope, setScope] = useState<WorkspaceScope>(
    initialScope === 'mine' && hasMine ? 'mine' : 'shared',
  )
  const [path, setPath] = useState(initialFolder)
  const [error, setError] = useState<string | null>(null)

  function onScopeChange(next: WorkspaceScope) {
    setScope(next)
    if (path === initialFolder) {
      setPath('')
    }
    setError(null)
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const checked = checkFolderInput(path)
    if ('error' in checked) {
      setError(checked.error)
      return
    }
    const conflict = onValidate(scope, checked.folder)
    if (conflict) {
      setError(conflict)
      return
    }
    onClose()
    onCreated(scope, checked.folder)
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent title="New folder" finalFocus={finalFocus}>
        <form className="flex flex-col gap-4 [&>*]:m-0 [&>*]:max-w-none" onSubmit={onSubmit}>
          <WorkspaceField scope={scope} hasMine={hasMine} onChange={onScopeChange} />
          <Field>
            <FieldLabel>Path</FieldLabel>
            <FieldInput
              required
              autoFocus
              autoComplete="off"
              spellCheck={false}
              placeholder="reports"
              value={path}
              onChange={(event) => {
                setPath(event.target.value)
                setError(null)
              }}
            />
            <FieldDescription>
              Lives only in the console until a file is saved in it.
            </FieldDescription>
          </Field>
          {error && (
            <p role="alert" className="text-sm text-danger">
              {error}
            </p>
          )}
          <DialogActions>
            <DialogClose render={<Button type="button" variant="quiet" />}>Cancel</DialogClose>
            <Button type="submit">Create folder</Button>
          </DialogActions>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export function UploadDialog({
  project,
  mine,
  shared,
  initialScope,
  initialFolder,
  finalFocus,
  onClose,
  onUploaded,
}: {
  project: string
  mine: Workspace | undefined
  shared: Workspace
  initialScope: WorkspaceScope
  initialFolder: string
  finalFocus?: FinalFocus
  onClose: () => void
  onUploaded: (scope: WorkspaceScope, paths: string[]) => void
}) {
  const { data: types } = useSuspenseQuery(fileTypesQuery())
  const extensions = types.map((type) => type.extension)
  const [scope, setScope] = useState<WorkspaceScope>(
    initialScope === 'mine' && mine ? 'mine' : 'shared',
  )
  const [folder, setFolder] = useState(initialFolder.replace(/\/$/, ''))
  const [files, setFiles] = useState<File[]>([])
  const [validationError, setValidationError] = useState<string | null>(null)
  const target = scope === 'mine' && mine ? mine : shared
  const ref: WorkspaceRef = { project, id: target.id }
  const refresh = useRefreshFolders(ref)

  const upload = useMutation({
    mutationFn: async () => {
      const checkedFolder = checkOptionalFolderInput(folder)
      if ('error' in checkedFolder) {
        throw new Error(checkedFolder.error)
      }
      if (files.length === 0) {
        throw new Error('Choose at least one file to upload.')
      }
      const prepared: { path: string; content: string }[] = []
      const decoder = new TextDecoder('utf-8', { fatal: true })
      for (const file of files) {
        const dot = file.name.lastIndexOf('.')
        const ext = dot >= 0 ? file.name.slice(dot).toLowerCase() : ''
        if (!extensions.includes(ext)) {
          throw new Error(
            `${file.name}: unsupported file type. Accepted types: ${extensions.join(', ')}.`,
          )
        }
        if (file.size > CLIENT_MAX_UPLOAD_BYTES) {
          throw new Error(
            `${file.name} (${formatBytes(file.size)}) is too large to upload as text.`,
          )
        }
        let content: string
        try {
          content = decoder.decode(await file.arrayBuffer())
        } catch {
          throw new Error(`${file.name} is not valid UTF-8 text.`)
        }
        prepared.push({ path: `${checkedFolder.folder}${file.name}`, content })
      }
      const created: string[] = []
      for (const item of prepared) {
        const saved = await createWorkspaceFile(ref, item.path, item.content)
        created.push(saved.path)
      }
      return created
    },
    onSettled: () => refresh(),
    onSuccess: (created) => {
      onClose()
      toast.add({
        title:
          created.length === 1 ? `Uploaded ${created[0]}.` : `Uploaded ${created.length} files.`,
      })
      onUploaded(scope, created)
    },
  })

  function onScopeChange(next: WorkspaceScope) {
    setScope(next)
    if (folder === initialFolder.replace(/\/$/, '')) {
      setFolder('')
    }
    upload.reset()
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent title="Upload files" finalFocus={finalFocus}>
        <DialogForm
          submit={files.length > 1 ? `Upload ${files.length} files` : 'Upload'}
          pending="Uploading…"
          isPending={upload.isPending}
          error={upload.error}
          disabled={files.length === 0}
          onSubmit={() => {
            setValidationError(null)
            upload.mutate()
          }}
        >
          <WorkspaceField scope={scope} hasMine={mine !== undefined} onChange={onScopeChange} />
          <Field>
            <FieldLabel>Folder</FieldLabel>
            <FieldInput
              autoComplete="off"
              spellCheck={false}
              placeholder="Top of workspace"
              value={folder}
              onChange={(event) => {
                setFolder(event.target.value)
                setValidationError(null)
                upload.reset()
              }}
            />
            <FieldDescription>
              Leave empty to upload at the top. Missing folders are made with the files.
            </FieldDescription>
          </Field>
          <Field>
            <FieldLabel>Files</FieldLabel>
            <input
              type="file"
              multiple
              accept={extensions.join(',')}
              onChange={(event) => {
                setFiles(Array.from(event.target.files ?? []))
                setValidationError(null)
                upload.reset()
              }}
              className="block w-full rounded-md border border-border-field bg-bg px-3 py-2 text-sm text-text file:mr-3 file:rounded-sm file:border-0 file:bg-hover file:px-2.5 file:py-1 file:text-sm file:font-medium file:text-text hover:file:bg-border focus-visible:outline-3 focus-visible:-outline-offset-1 focus-visible:outline-accent"
            />
            <FieldDescription>
              Text files only ({extensions.join(', ')}), within the workspace file size limit.
            </FieldDescription>
          </Field>
          {validationError && (
            <p role="alert" className="text-sm text-danger">
              {validationError}
            </p>
          )}
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}

export function RenameDialog({
  workspace,
  finalFocus,
  item,
  draftOnly,
  unsavedFile,
  onValidateDraft,
  onClose,
  onMoved,
}: {
  workspace: WorkspaceRef
  finalFocus?: FinalFocus
  item: ScopedItem
  draftOnly: boolean
  unsavedFile: string | undefined
  onValidateDraft: (folderPath: string) => string | null
  onClose: () => void
  onMoved: (to: string) => void
}) {
  const move = useMove(workspace)
  const parent = parentOf(item.path)
  const currentName = baseName(item.path)
  const [name, setName] = useState(currentName)
  const [localError, setLocalError] = useState<string | null>(null)
  const what = item.folder ? 'folder' : 'file'
  const itemId = treeId(item.scope, item.path)
  const holdsUnsaved =
    unsavedFile !== undefined &&
    (item.folder ? unsavedFile.startsWith(itemId) : unsavedFile === itemId)

  function onSubmit() {
    const checked = checkNameInput(name)
    if ('error' in checked) {
      setLocalError(checked.error)
      return
    }
    const from = item.path.replace(/\/$/, '')
    const to = `${parent}${checked.name}`
    if (draftOnly) {
      const conflict = onValidateDraft(`${to}/`)
      if (conflict) {
        setLocalError(conflict)
        return
      }
      onClose()
      toast.add({ title: `Renamed ${from} to ${to}.` })
      onMoved(to)
      return
    }
    move.mutate(
      { path: from, to, folder: item.folder },
      {
        onSuccess: () => {
          onClose()
          toast.add({ title: `Renamed ${from} to ${to}.` })
          onMoved(to)
        },
      },
    )
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent title={`Rename ${what}`} finalFocus={finalFocus}>
        <DialogForm
          submit="Rename"
          pending="Renaming…"
          isPending={move.isPending}
          error={localError ? null : move.error}
          disabled={name.trim() === currentName || holdsUnsaved}
          onSubmit={onSubmit}
        >
          <Field>
            <FieldLabel>Name</FieldLabel>
            <FieldInput
              required
              autoFocus
              autoComplete="off"
              spellCheck={false}
              value={name}
              onChange={(event) => {
                setName(event.target.value)
                setLocalError(null)
              }}
            />
            <FieldDescription>
              {item.folder
                ? 'Every file inside keeps its relative path.'
                : 'A new extension changes its type, if its content suits the new one.'}
            </FieldDescription>
          </Field>
          {holdsUnsaved && (
            <Banner tone="warn" className="mb-0">
              Save <code>{unsavedFile}</code> first: it has changes not saved yet.
            </Banner>
          )}
          {localError && (
            <p role="alert" className="text-sm text-danger">
              {localError}
            </p>
          )}
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}

export function MoveDialog({
  workspace,
  finalFocus,
  item,
  draftOnly,
  unsavedFile,
  onValidateDraft,
  onClose,
  onMoved,
}: {
  workspace: WorkspaceRef
  finalFocus?: FinalFocus
  item: ScopedItem
  draftOnly: boolean
  unsavedFile: string | undefined
  onValidateDraft: (folderPath: string) => string | null
  onClose: () => void
  onMoved: (to: string) => void
}) {
  const move = useMove(workspace)
  const from = item.path.replace(/\/$/, '')
  const currentParent = parentOf(item.path).replace(/\/$/, '')
  const name = baseName(item.path)
  const [destination, setDestination] = useState(currentParent)
  const [localError, setLocalError] = useState<string | null>(null)
  const what = item.folder ? 'folder' : 'file'
  const itemId = treeId(item.scope, item.path)
  const holdsUnsaved =
    unsavedFile !== undefined &&
    (item.folder ? unsavedFile.startsWith(itemId) : unsavedFile === itemId)

  const checkedDest = checkOptionalFolderInput(destination)
  const preview =
    'error' in checkedDest ? `${from}` : `${checkedDest.folder}${name}`

  function onSubmit() {
    if ('error' in checkedDest) {
      setLocalError(checkedDest.error)
      return
    }
    const to = `${checkedDest.folder}${name}`
    if (item.folder && `${to}/`.startsWith(item.path)) {
      setLocalError('A folder cannot move into itself.')
      return
    }
    if (draftOnly) {
      const conflict = onValidateDraft(`${to}/`)
      if (conflict) {
        setLocalError(conflict)
        return
      }
      onClose()
      toast.add({ title: `Moved ${from} to ${to}.` })
      onMoved(to)
      return
    }
    move.mutate(
      { path: from, to, folder: item.folder },
      {
        onSuccess: () => {
          onClose()
          toast.add({ title: `Moved ${from} to ${to}.` })
          onMoved(to)
        },
      },
    )
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent title={`Move ${what}`} finalFocus={finalFocus}>
        <DialogForm
          submit="Move"
          pending="Moving…"
          isPending={move.isPending}
          error={localError ? null : move.error}
          disabled={preview === from || holdsUnsaved}
          onSubmit={onSubmit}
        >
          <Field>
            <FieldLabel>Destination folder</FieldLabel>
            <FieldInput
              autoFocus
              autoComplete="off"
              spellCheck={false}
              placeholder="Top of workspace"
              value={destination}
              onChange={(event) => {
                setDestination(event.target.value)
                setLocalError(null)
              }}
            />
            <FieldDescription>
              Leave empty to move to the top. Moves to <code>{preview}</code>.
            </FieldDescription>
          </Field>
          {holdsUnsaved && (
            <Banner tone="warn" className="mb-0">
              Save <code>{unsavedFile}</code> first: it has changes not saved yet.
            </Banner>
          )}
          {localError && (
            <p role="alert" className="text-sm text-danger">
              {localError}
            </p>
          )}
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}

export function DeleteDialog({
  workspace,
  finalFocus,
  item,
  draftOnly,
  onClose,
  onDeleted,
}: {
  workspace: WorkspaceRef
  finalFocus?: FinalFocus
  item: ScopedItem
  draftOnly: boolean
  onClose: () => void
  onDeleted: () => void
}) {
  const remove = useDelete(workspace)
  const what = item.folder ? 'folder' : 'file'

  function onDelete() {
    if (draftOnly) {
      onClose()
      toast.add({ title: `Deleted folder ${item.path}.` })
      onDeleted()
      return
    }
    remove.mutate(
      { path: item.path, folder: item.folder },
      {
        onSuccess: () => {
          onClose()
          toast.add({ title: `Deleted ${what} ${item.path}.` })
          onDeleted()
        },
      },
    )
  }

  return (
    <AlertDialog open onOpenChange={(open) => !open && onClose()}>
      <AlertDialogContent finalFocus={finalFocus}>
        <AlertDialogTitle>Delete {what}</AlertDialogTitle>
        <AlertDialogDescription>
          {draftOnly ? (
            <>
              This removes empty folder <code>{item.path}</code> from the tree.
            </>
          ) : item.folder ? (
            <>
              This deletes <code>{item.path}</code> and every file in it.
            </>
          ) : (
            <>
              This deletes <code>{item.path}</code>.
            </>
          )}{' '}
          It cannot be undone.
        </AlertDialogDescription>
        <ErrorMessage error={remove.error} />
        <AlertDialogActions>
          <AlertDialogClose render={<Button type="button" variant="quiet" />}>
            Cancel
          </AlertDialogClose>
          <Button type="button" variant="danger" disabled={remove.isPending} onClick={onDelete}>
            <Icon name="delete" />
            {remove.isPending ? 'Deleting…' : `Delete ${what}`}
          </Button>
        </AlertDialogActions>
      </AlertDialogContent>
    </AlertDialog>
  )
}
