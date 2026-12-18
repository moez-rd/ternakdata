import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { meQuery } from '@/api/me'
import { FormPage, FormSection } from '@/components/templates/FormPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { useCreateProject } from '@/features/projects/api'
import { SLUG_PATTERN, slugify } from '@/lib/slug'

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
  // null until the user edits the slug; until then it follows the display name.
  const [editedSlug, setEditedSlug] = useState<string | null>(null)
  const slug = editedSlug ?? slugify(displayName)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    createProject.mutate(
      { slug, display_name: displayName },
      {
        onSuccess: (project) =>
          navigate({
            to: '/p/$project',
            params: { project: project.slug },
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
        <label>
          Display name
          <input
            required
            maxLength={100}
            value={displayName}
            onChange={(event) => setDisplayName(event.target.value)}
          />
        </label>
        <label>
          Slug
          <input
            required
            pattern={SLUG_PATTERN}
            value={slug}
            onChange={(event) => setEditedSlug(event.target.value)}
          />
          <small className="text-muted">
            3 to 40 lowercase letters, digits or hyphens, starting with a letter. It cannot be
            changed later.
          </small>
        </label>
      </FormSection>
    </FormPage>
  )
}
