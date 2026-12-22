import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { meQuery } from '@/api/me'
import { FormPage, FormSection } from '@/components/templates/FormPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { useCreateServiceAccount } from '@/features/service-accounts/api'
import { ACCOUNT_NAME_PATTERN } from '@/lib/accountName'
import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'

export const Route = createFileRoute('/service-accounts/new')({
  staticData: { template: true },
  loader: ({ context }) => context.queryClient.ensureQueryData(meQuery()),
  component: NewServiceAccountPage,
})

function NewServiceAccountPage() {
  const { data: me } = useSuspenseQuery(meQuery())
  const breadcrumb: BreadcrumbItem[] = [
    { label: 'Service accounts', to: '/service-accounts' },
    { label: 'Create' },
  ]

  if (!me.is_platform_admin) {
    return (
      <div className="flex max-w-[640px] flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader breadcrumb={breadcrumb} title="Create service account" />
        <p className="m-0 text-muted">Only platform admins create service accounts.</p>
      </div>
    )
  }

  return <CreateServiceAccountForm breadcrumb={breadcrumb} />
}

function CreateServiceAccountForm({ breadcrumb }: { breadcrumb: BreadcrumbItem[] }) {
  const navigate = useNavigate()
  const create = useCreateServiceAccount()
  const [name, setName] = useState('')

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    create.mutate(
      { name },
      {
        onSuccess: (account) =>
          navigate({
            to: '/service-accounts/$account',
            params: { account: account.id },
            search: { created: true },
          }),
      },
    )
  }

  return (
    <FormPage
      breadcrumb={breadcrumb}
      title="Create service account"
      submitLabel={create.isPending ? 'Creating…' : 'Create service account'}
      pending={create.isPending}
      error={create.error}
      cancel={{ to: '/service-accounts' }}
      onSubmit={onSubmit}
    >
      <FormSection title="General">
        <Field
          label="Name"
          hint={
            <>
              3 to 40 lowercase letters, digits or hyphens, starting with a letter, such as{' '}
              <code>finance-dashboard</code>. Project owners add it by this name.
            </>
          }
        >
          <Input
            required
            pattern={ACCOUNT_NAME_PATTERN}
            autoComplete="off"
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        </Field>
      </FormSection>
    </FormPage>
  )
}
