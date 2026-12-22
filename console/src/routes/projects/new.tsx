import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { meQuery } from '@/api/me'
import { FormPage, FormSection } from '@/components/templates/FormPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { useCreateProject } from '@/features/projects/api'
import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'

export const Route = createFileRoute('/projects/new')({
  staticData: { template: true },
  loader: ({ context }) => context.queryClient.ensureQueryData(meQuery()),
  component: NewProjectPage,
})

function NewProjectPage() {
  const { data: me } = useSuspenseQuery(meQuery())
  const breadcrumb: BreadcrumbItem[] = [
    { label: 'Projects', to: '/projects' },
    { label: 'Create' },
  ]

  if (!me.is_platform_admin) {
    return (
      <div className="flex max-w-[640px] flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader breadcrumb={breadcrumb} title="Create project" />
        <p className="m-0 text-muted">Only platform admins create projects.</p>
      </div>
    )
  }

  return <CreateProjectForm breadcrumb={breadcrumb} />
}

function CreateProjectForm({ breadcrumb }: { breadcrumb: BreadcrumbItem[] }) {
  const navigate = useNavigate()
  const createProject = useCreateProject()
  const [displayName, setDisplayName] = useState('')

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    createProject.mutate(
      { display_name: displayName },
      {
        onSuccess: (project) =>
          navigate({
            to: '/p/$project',
            params: { project: project.id },
            search: { created: true },
          }),
      },
    )
  }

  return (
    <FormPage
      breadcrumb={breadcrumb}
      title="Create project"
      submitLabel={createProject.isPending ? 'Creating…' : 'Create project'}
      pending={createProject.isPending}
      error={createProject.error}
      cancel={{ to: '/projects' }}
      onSubmit={onSubmit}
    >
      <FormSection title="General">
        <Field label="Display name">
          <Input
            required
            maxLength={100}
            value={displayName}
            onChange={(event) => setDisplayName(event.target.value)}
          />
        </Field>
      </FormSection>
    </FormPage>
  )
}
