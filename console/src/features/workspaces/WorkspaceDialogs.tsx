import { useQuery } from '@tanstack/react-query'
import { useState, type ComponentProps } from 'react'
import { meQuery } from '@/api/me'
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
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { Field, FieldDescription, FieldInput, FieldLabel } from '@/components/ui/Field'
import { Select } from '@/components/ui/Select'
import type { ExplorerDialog } from '@/features/workspaces/workspaceExplorer'
import {
  useWorkspaceExplorer,
  useWorkspaceExplorerState,
} from '@/features/workspaces/workspaceExplorerContext'
import {
  checkOptionalFolderInput,
  mineLabel,
  type WorkspaceScope,
} from '@/features/workspaces/workspacePaths'

type FinalFocus = ComponentProps<typeof AlertDialogContent>['finalFocus']

export function WorkspaceDialogs({ finalFocus }: { finalFocus?: FinalFocus }) {
  const dialog = useWorkspaceExplorerState((snap) => snap.dialog)
  if (!dialog) {
    return null
  }
  if (dialog.kind === 'upload') {
    return <UploadDialog dialog={dialog} finalFocus={finalFocus} />
  }
  if (dialog.kind === 'move') {
    return <MoveDialog dialog={dialog} finalFocus={finalFocus} />
  }
  return <DeleteDialog dialog={dialog} finalFocus={finalFocus} />
}

function WorkspaceField({
  scope,
  hasMine,
  onChange,
}: {
  scope: WorkspaceScope
  hasMine: boolean
  onChange: (scope: WorkspaceScope) => void
}) {
  const { data: me } = useQuery(meQuery())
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
          { value: 'shared', label: 'Shared' },
          { value: 'mine', label: mineLabel(me) },
        ]}
      />
    </Field>
  )
}

function UploadDialog({
  dialog,
  finalFocus,
}: {
  dialog: Extract<ExplorerDialog, { kind: 'upload' }>
  finalFocus?: FinalFocus
}) {
  const explorer = useWorkspaceExplorer()
  const extensions = explorer.fileTypes.map((type) => type.extension)
  const [scope, setScope] = useState<WorkspaceScope>(
    dialog.initialScope === 'mine' && explorer.hasMine ? 'mine' : 'shared',
  )
  const [folder, setFolder] = useState(dialog.initialFolder)
  const [files, setFiles] = useState<File[]>([])

  function onScopeChange(next: WorkspaceScope) {
    setScope(next)
    if (folder === dialog.initialFolder) {
      setFolder('')
    }
    explorer.clearError()
  }

  return (
    <Dialog open onOpenChange={(open) => !open && explorer.closeDialog()}>
      <DialogContent title="Upload files" finalFocus={finalFocus}>
        <DialogForm
          submit={files.length > 1 ? `Upload ${files.length} files` : 'Upload'}
          pending="Uploading…"
          isPending={dialog.pending}
          error={dialog.error}
          disabled={files.length === 0}
          onSubmit={() => void explorer.submitUpload({ scope, folder, files })}
        >
          <WorkspaceField scope={scope} hasMine={explorer.hasMine} onChange={onScopeChange} />
          <Field>
            <FieldLabel>Folder</FieldLabel>
            <FieldInput
              autoComplete="off"
              spellCheck={false}
              placeholder="Top of workspace"
              value={folder}
              onChange={(event) => {
                setFolder(event.target.value)
                explorer.clearError()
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
                explorer.clearError()
              }}
              className="block w-full rounded-md border border-border-field bg-bg px-3 py-2 text-sm text-text file:mr-3 file:rounded-sm file:border-0 file:bg-hover file:px-2.5 file:py-1 file:text-sm file:font-medium file:text-text hover:file:bg-border focus-visible:outline-3 focus-visible:-outline-offset-1 focus-visible:outline-accent"
            />
            <FieldDescription>
              Text files only ({extensions.join(', ')}), within the workspace file size limit.
            </FieldDescription>
          </Field>
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}

function MoveDialog({
  dialog,
  finalFocus,
}: {
  dialog: Extract<ExplorerDialog, { kind: 'move' }>
  finalFocus?: FinalFocus
}) {
  const explorer = useWorkspaceExplorer()
  const [destination, setDestination] = useState(dialog.initialDestination)
  const what = dialog.item.folder ? 'folder' : 'file'
  const checkedDest = checkOptionalFolderInput(destination)
  const preview = 'error' in checkedDest ? dialog.from : `${checkedDest.folder}${dialog.name}`

  return (
    <Dialog open onOpenChange={(open) => !open && explorer.closeDialog()}>
      <DialogContent title={`Move ${what}`} finalFocus={finalFocus}>
        <DialogForm
          submit="Move"
          pending="Moving…"
          isPending={dialog.pending}
          error={dialog.error}
          disabled={preview === dialog.from || dialog.blockedByUnsaved !== null}
          onSubmit={() => void explorer.submitMove(destination)}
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
                explorer.clearError()
              }}
            />
            <FieldDescription>
              Leave empty to move to the top. Moves to <code>{preview}</code>.
            </FieldDescription>
          </Field>
          {dialog.blockedByUnsaved && (
            <Banner tone="warn" className="mb-0">
              Save <code>{dialog.blockedByUnsaved}</code> first: it has changes not saved yet.
            </Banner>
          )}
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}

function DeleteDialog({
  dialog,
  finalFocus,
}: {
  dialog: Extract<ExplorerDialog, { kind: 'delete' }>
  finalFocus?: FinalFocus
}) {
  const explorer = useWorkspaceExplorer()
  const what = dialog.item.folder ? 'folder' : 'file'

  return (
    <AlertDialog open onOpenChange={(open) => !open && explorer.closeDialog()}>
      <AlertDialogContent finalFocus={finalFocus}>
        <AlertDialogTitle>Delete {what}</AlertDialogTitle>
        <AlertDialogDescription>
          {dialog.impact === 'empty-folder' ? (
            <>
              This removes empty folder <code>{dialog.item.path}</code> from the tree.
            </>
          ) : dialog.impact === 'folder-contents' ? (
            <>
              This deletes <code>{dialog.item.path}</code> and every file in it.
            </>
          ) : (
            <>
              This deletes <code>{dialog.item.path}</code>.
            </>
          )}{' '}
          It cannot be undone.
        </AlertDialogDescription>
        <ErrorMessage error={dialog.error} />
        <AlertDialogActions>
          <AlertDialogClose render={<Button type="button" variant="quiet" />}>
            Cancel
          </AlertDialogClose>
          <Button
            type="button"
            variant="danger"
            disabled={dialog.pending}
            onClick={() => void explorer.confirmDelete()}
          >
            <Icon name="delete" />
            {dialog.pending ? 'Deleting…' : `Delete ${what}`}
          </Button>
        </AlertDialogActions>
      </AlertDialogContent>
    </AlertDialog>
  )
}
