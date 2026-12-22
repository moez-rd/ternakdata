import { useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { fieldError, type ServiceAccount, type TokenCreate } from '@/api/client'
import { DialogForm } from '@/components/DialogForm'
import { Dialog, DialogContent } from '@/components/ui/Dialog'
import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
import { Select } from '@/components/ui/Select'
import { ACCOUNT_NAME_PATTERN, ACCOUNT_NAME_RULE } from '@/features/service-accounts/accountName'
import {
  useCreateServiceAccount,
  useCreateToken,
  useUpdateServiceAccount,
} from '@/features/service-accounts/api'
import { toast } from '@/lib/toast'

interface DialogProps {
  project: string
  open: boolean
  onOpenChange: (open: boolean) => void
}

function NameField({
  error,
  value,
  onChange,
}: {
  error: unknown
  value: string
  onChange: (value: string) => void
}) {
  return (
    <Field label="Name" hint={ACCOUNT_NAME_RULE} error={fieldError(error, 'name')}>
      <Input
        required
        pattern={ACCOUNT_NAME_PATTERN}
        title={ACCOUNT_NAME_RULE}
        autoComplete="off"
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </Field>
  )
}

/** An error the name field does not show itself. */
function otherError(error: Error | null): Error | null {
  return fieldError(error, 'name') === null ? error : null
}

export function CreateServiceAccountDialog({ project, open, onOpenChange }: DialogProps) {
  const navigate = useNavigate()
  const create = useCreateServiceAccount(project)
  const [name, setName] = useState('')

  function handleOpenChange(next: boolean) {
    onOpenChange(next)
    if (!next) {
      setName('')
      create.reset()
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        title="Create service account"
        description="It becomes a member of this project. Next, give it a token to call the API and MCP server."
      >
        <DialogForm
          submit="Create service account"
          pending="Creating…"
          error={otherError(create.error)}
          isPending={create.isPending}
          onSubmit={() =>
            create.mutate(
              { name },
              {
                onSuccess: (account) => {
                  handleOpenChange(false)
                  void navigate({
                    to: '/p/$project/service-accounts/$account',
                    params: { project, account: account.id },
                    search: { created: true },
                  })
                },
              },
            )
          }
        >
          <NameField error={create.error} value={name} onChange={setName} />
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}

export function EditServiceAccountDialog({
  project,
  account,
  open,
  onOpenChange,
}: DialogProps & { account: ServiceAccount }) {
  const rename = useUpdateServiceAccount(project, account.id)
  // null until edited: the name it has now.
  const [edited, setEdited] = useState<string | null>(null)
  const name = edited ?? account.name

  function handleOpenChange(next: boolean) {
    onOpenChange(next)
    if (!next) {
      setEdited(null)
      rename.reset()
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        title="Edit service account"
        description="Its tokens and what it may reach stay: they belong to the account, not to its name."
      >
        <DialogForm
          submit="Save"
          pending="Saving…"
          error={otherError(rename.error)}
          isPending={rename.isPending}
          disabled={name === account.name}
          onSubmit={() =>
            rename.mutate(
              { name },
              {
                onSuccess: () => {
                  handleOpenChange(false)
                  toast.add({ title: 'Name saved.' })
                },
              },
            )
          }
        >
          <NameField error={rename.error} value={name} onChange={setEdited} />
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}

const LIFETIMES: { value: string; label: string }[] = [
  { value: '30', label: '30 days' },
  { value: '90', label: '90 days' },
  { value: '365', label: '1 year' },
  { value: '', label: 'No expiry' },
]

export function CreateTokenDialog({
  project,
  account,
  open,
  onOpenChange,
  onCreated,
}: DialogProps & { account: string; onCreated: (token: string) => void }) {
  const create = useCreateToken(project, account)
  const [name, setName] = useState('')
  const [lifetime, setLifetime] = useState('90')

  function handleOpenChange(next: boolean) {
    onOpenChange(next)
    if (!next) {
      setName('')
      setLifetime('90')
      create.reset()
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        title="Create token"
        description="The token is shown once after creation; Ternakdata keeps only its hash."
      >
        <DialogForm
          submit="Create token"
          pending="Creating…"
          error={create.error}
          isPending={create.isPending}
          onSubmit={() => {
            const body: TokenCreate = {
              name,
              expires_in_days: lifetime === '' ? null : (Number(lifetime) as 30 | 90 | 365),
            }
            create.mutate(body, {
              onSuccess: (created) => {
                handleOpenChange(false)
                onCreated(created.token)
              },
            })
          }}
        >
          <Field label="Name" hint="Where it is used, to tell it apart.">
            <Input
              required
              maxLength={100}
              autoComplete="off"
              placeholder="production"
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </Field>
          <Field label="Expires after">
            <Select value={lifetime} onValueChange={setLifetime} options={LIFETIMES} />
          </Field>
        </DialogForm>
      </DialogContent>
    </Dialog>
  )
}
