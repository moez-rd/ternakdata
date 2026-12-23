import { useSuspenseQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { fieldError, type Group } from '@/api/client'
import { DeleteDialog } from '@/components/DeleteForm'
import { DialogForm } from '@/components/DialogForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
import { Select } from '@/components/ui/Select'
import { canJoin, deletedWith } from '@/features/grants/groups'
import {
  useAddToGroup,
  useCreateGroup,
  useDeleteGroup,
  useRenameGroup,
  useTakeOutOfGroup,
} from '@/features/grants/groupsApi'
import { membersQuery } from '@/features/projects/api'
import { memberLabel } from '@/features/service-accounts/candidates'
import { toast } from '@/lib/toast'

interface DialogProps {
  project: string
  open: boolean
  onOpenChange: (open: boolean) => void
}

export function CreateGroupDialog({
  project,
  open,
  onOpenChange,
  onCreated,
}: DialogProps & { onCreated: (group: Group) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title="Create group"
        description="People and service accounts that are given access together. Add its members next."
      >
        <GroupNameForm
          submit="Create group"
          pending="Creating…"
          save={useCreateGroup(project)}
          onSaved={(group) => {
            onOpenChange(false)
            onCreated(group)
          }}
        />
      </DialogContent>
    </Dialog>
  )
}

export function RenameGroupDialog({
  project,
  group,
  open,
  onOpenChange,
}: DialogProps & { group: Group }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="Rename group" description="Its members and grants stay.">
        <GroupNameForm
          now={group.display_name}
          submit="Save"
          pending="Saving…"
          save={useRenameGroup(project, group.id)}
          onSaved={() => {
            onOpenChange(false)
            toast.add({ title: 'Name saved.' })
          }}
        />
      </DialogContent>
    </Dialog>
  )
}

/** Mounted while its dialog is open, so the name starts afresh each time. */
function GroupNameForm({
  now = '',
  submit,
  pending,
  save,
  onSaved,
}: {
  now?: string
  submit: string
  pending: string
  save: ReturnType<typeof useCreateGroup>
  onSaved: (group: Group) => void
}) {
  const [name, setName] = useState(now)
  const nameError = fieldError(save.error, 'display_name')
  return (
    <DialogForm
      submit={submit}
      pending={pending}
      error={nameError === null ? save.error : null}
      isPending={save.isPending}
      disabled={name === now}
      onSubmit={() => save.mutate(name, { onSuccess: onSaved })}
    >
      <Field label="Name" error={nameError}>
        <Input
          required
          maxLength={100}
          autoComplete="off"
          value={name}
          onChange={(event) => {
            setName(event.target.value)
            save.reset()
          }}
        />
      </Field>
    </DialogForm>
  )
}

export function DeleteGroupDialog({
  project,
  group,
  open,
  onOpenChange,
}: DialogProps & { group: Group }) {
  return (
    <DeleteDialog
      noun="group"
      name={group.display_name}
      remove={useDeleteGroup(project, group.id)}
      onDeleted={() => undefined}
      open={open}
      onOpenChange={onOpenChange}
    >
      {deletedWith(group)}
    </DeleteDialog>
  )
}

/** Who is in the group. Each change works at once, so there is nothing to save. */
export function GroupMembersDialog({
  project,
  group,
  open,
  onOpenChange,
}: DialogProps & { group: Group }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title={`Members of ${group.display_name}`}
        description="They have all that the group's grants give. Changes work at once."
      >
        <GroupMembers project={project} group={group} />
      </DialogContent>
    </Dialog>
  )
}

function GroupMembers({ project, group }: { project: string; group: Group }) {
  const { data: members } = useSuspenseQuery(membersQuery(project))
  const add = useAddToGroup(project, group.id)
  const takeOut = useTakeOutOfGroup(project, group.id)
  const [picked, setPicked] = useState('')
  const options = canJoin(members, group)
  const isPending = add.isPending || takeOut.isPending

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    takeOut.reset()
    add.mutate(picked, { onSuccess: () => setPicked('') })
  }

  return (
    <div className="flex flex-col gap-4">
      <form onSubmit={onSubmit}>
        <Field
          label="Add a member"
          hint="Owners are not listed: they reach everything without a group."
        >
          <div className="flex flex-wrap gap-2">
            <Select
              className="min-w-0 flex-1"
              placeholder={options.length > 0 ? 'Pick a member' : 'No other member'}
              disabled={options.length === 0}
              value={picked}
              onValueChange={setPicked}
              options={options.map((member) => ({
                value: member.user_id,
                label: memberLabel(member),
              }))}
            />
            <Button type="submit" variant="quiet" disabled={picked === '' || isPending}>
              {add.isPending ? 'Adding…' : 'Add'}
            </Button>
          </div>
        </Field>
      </form>
      <ErrorMessage error={add.error ?? takeOut.error} />
      {group.members.length === 0 ? (
        <p className="m-0 text-muted">Nobody is in it yet.</p>
      ) : (
        <ul className="m-0 flex list-none flex-col p-0">
          {group.members.map((member) => (
            <li
              key={member.user_id}
              className="flex items-center justify-between gap-3 border-t border-border py-2"
            >
              <span className="inline-flex min-w-0 items-center gap-2 [overflow-wrap:anywhere]">
                <Icon
                  name={member.service_account ? 'service-accounts' : 'person'}
                  className="text-muted"
                />
                {memberLabel(member)}
              </span>
              <Button
                type="button"
                variant="quiet"
                size="sm"
                aria-label={`Remove ${memberLabel(member)}`}
                disabled={isPending}
                onClick={() => {
                  add.reset()
                  takeOut.mutate(member.user_id)
                }}
              >
                Remove
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
