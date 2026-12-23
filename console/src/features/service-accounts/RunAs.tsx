import { useSuspenseQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useState } from 'react'
import type { RunAs } from '@/api/client'
import { Badge } from '@/components/ui/Badge'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Field } from '@/components/ui/Field'
import { Select } from '@/components/ui/Select'
import { runAsText } from '@/features/service-accounts/accountName'
import { serviceAccountsQuery } from '@/features/service-accounts/api'
import { CreateServiceAccountDialog } from '@/features/service-accounts/dialogs'

/** Picks the service account a target or a query endpoint runs as, or creates one. Load serviceAccountsQuery in
 * the loader first. */
export function RunAsField({
  project,
  value,
  onChange,
  hint = 'The service account every run runs as, whoever or whatever starts it.',
  error,
}: {
  project: string
  /** The account's id; '' until picked. */
  value: string
  onChange: (id: string) => void
  hint?: string
  error?: string | null
}) {
  const { data: accounts } = useSuspenseQuery(serviceAccountsQuery(project))
  const [creating, setCreating] = useState(false)
  const picked = accounts.find((account) => account.id === value)

  return (
    <>
      <Field label="Run as" hint={hint} error={error}>
        <div className="flex flex-wrap gap-2">
          <Select
            className="min-w-0 flex-1"
            placeholder={accounts.length > 0 ? 'Pick a service account' : 'No service account yet'}
            disabled={accounts.length === 0}
            value={value}
            onValueChange={onChange}
            options={accounts.map((account) => ({ value: account.id, label: runAsText(account) }))}
          />
          <Button type="button" variant="quiet" onClick={() => setCreating(true)}>
            New service account
          </Button>
        </div>
      </Field>
      {picked && !picked.enabled && (
        <Banner tone="warn" className="mb-0">
          Service account {picked.name} is disabled: nothing runs as it until an owner enables it.
        </Banner>
      )}
      <CreateServiceAccountDialog
        project={project}
        open={creating}
        onOpenChange={setCreating}
        onCreated={(account) => onChange(account.id)}
      />
    </>
  )
}

/** The service account a target, a run or a query endpoint runs as, as a link to it. */
export function RunAsLink({ project, account }: { project: string; account: RunAs }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <Link to="/p/$project/service-accounts/$account" params={{ project, account: account.id }}>
        {account.name}
      </Link>
      {!account.enabled && <Badge>disabled</Badge>}
    </span>
  )
}
