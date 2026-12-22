import { useQuery } from '@tanstack/react-query'
import { useState, type ComponentProps } from 'react'
import type { Workspace } from '@/api/client'
import { DeleteDialog } from '@/components/DeleteForm'
import { DialogForm } from '@/components/DialogForm'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
import { RadioCards } from '@/components/ui/RadioCards'
import {
  useCreateWorkspace,
  useDeleteWorkspace,
  useRenameWorkspace,
  workspaceQuery,
} from '@/features/workspaces/api'
import { toast } from '@/lib/toast'

interface DialogProps {
  project: string
  onClose: () => void
  /** Where focus goes once it closes. */
  finalFocus?: ComponentProps<typeof DialogContent>['finalFocus']
}

/** What is done to a workspace: one is added, or this one is renamed or deleted. */
export type WorkspaceAction =
  | { kind: 'new' }
  | { kind: 'rename'; workspace: Workspace }
  | { kind: 'delete'; workspace: Workspace }

/** The dialog of `action`, if any. */
export function WorkspaceManageDialogs({
  action,
  mayAddPrivate,
  onCreated,
  leave,
  ...dialog
}: DialogProps & {
  action: WorkspaceAction | null
  /** Only members of the project have private workspaces in it. */
  mayAddPrivate: boolean
  onCreated: (workspace: Workspace) => void
  /** Closes a file of the workspace that is open, once the workspace is deleted. */
  leave: (workspace: Workspace) => Promise<void>
}) {
  switch (action?.kind) {
    case undefined:
      return null
    case 'new':
      return <NewWorkspaceDialog {...dialog} mayAddPrivate={mayAddPrivate} onCreated={onCreated} />
    case 'rename':
      return <RenameWorkspaceDialog {...dialog} workspace={action.workspace} />
    case 'delete':
      return (
        <DeleteWorkspaceDialog
          {...dialog}
          workspace={action.workspace}
          leave={() => leave(action.workspace)}
        />
      )
  }
}

function NameField({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  return (
    <Field label="Name">
      <Input
        required
        autoComplete="off"
        maxLength={100}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </Field>
  )
}

function NewWorkspaceDialog({
  project,
  mayAddPrivate,
  onClose,
  onCreated,
  finalFocus,
}: DialogProps & { mayAddPrivate: boolean; onCreated: (workspace: Workspace) => void }) {
  const create = useCreateWorkspace(project)
  const [name, setName] = useState('')
  const [access, setAccess] = useState<'shared' | 'private'>('shared')
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        title="New workspace"
        description="A place of its own for the files of one piece of work."
        finalFocus={finalFocus}
      >
        <DialogForm
          submit="Create"
          pending="Creating…"
          error={create.error}
          isPending={create.isPending}
          disabled={!name.trim()}
          onSubmit={() =>
            create.mutate(
              { display_name: name, private: access === 'private' },
              {
                onSuccess: (workspace) => {
                  onClose()
                  onCreated(workspace)
                },
              },
            )
          }
        >
          <NameField value={name} onChange={setName} />
          {mayAddPrivate && (
            <RadioCards
              label="Who sees it"
              value={access}
              onValueChange={setAccess}
              options={[
                {
                  value: 'shared',
                  title: 'Shared',
                  hint: 'Every member reads and writes it. Code can be published from it.',
                },
                { value: 'private', title: 'Private', hint: 'Only you see it.' },
              ]}
            />
          )}
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}

function RenameWorkspaceDialog({
  project,
  workspace,
  onClose,
  finalFocus,
}: DialogProps & { workspace: Workspace }) {
  const rename = useRenameWorkspace({ project, id: workspace.id })
  const [name, setName] = useState(workspace.display_name)
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        title="Rename workspace"
        description="The addresses of its files stay the same."
        finalFocus={finalFocus}
      >
        <DialogForm
          submit="Rename"
          pending="Renaming…"
          error={rename.error}
          isPending={rename.isPending}
          disabled={!name.trim() || name.trim() === workspace.display_name}
          onSubmit={() =>
            rename.mutate(name, {
              onSuccess: (renamed) => {
                onClose()
                toast.add({
                  title: `Renamed ${workspace.display_name} to ${renamed.display_name}.`,
                })
              },
            })
          }
        >
          <NameField value={name} onChange={setName} />
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}

function DeleteWorkspaceDialog({
  project,
  workspace,
  leave,
  onClose,
  finalFocus,
}: DialogProps & { workspace: Workspace; leave: () => Promise<void> }) {
  const ref = { project, id: workspace.id }
  const { data, isFetching } = useQuery(workspaceQuery(ref))
  const remove = useDeleteWorkspace(ref, leave)
  return (
    <DeleteDialog
      noun="workspace"
      name={workspace.display_name}
      remove={remove}
      onDeleted={onClose}
      open
      onOpenChange={(open) => !open && onClose()}
      finalFocus={finalFocus}
    >
      {isFetching ? 'Counting its files…' : <Loss files={data?.file_count} />} It cannot be undone.
      {!workspace.private && ' Versions published from it stay, and keep running.'}
    </DeleteDialog>
  )
}

/** What goes with a workspace; `files` is undefined when they could not be counted. */
function Loss({ files }: { files: number | undefined }) {
  if (files === 0) {
    return 'This workspace holds no files.'
  }
  const what =
    files === undefined
      ? 'every file'
      : `${files.toLocaleString()} ${files === 1 ? 'file' : 'files'}`
  return (
    <>
      This deletes <strong>{what}</strong> in this workspace.
    </>
  )
}
