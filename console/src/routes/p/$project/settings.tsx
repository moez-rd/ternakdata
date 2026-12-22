import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { meQuery } from '@/api/me'
import { DeleteDialog } from '@/components/DeleteForm'
import { Icon } from '@/components/Icon'
import { FormPage, FormSection } from '@/components/templates/FormPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import { Banner } from '@/components/ui/Banner'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { Button } from '@/components/ui/Button'
import { Details } from '@/components/ui/Details'
import {
  projectQuery,
  useCanManageProject,
  useDeleteProject,
  useRenameProject,
} from '@/features/projects/api'
import { formatDateTime } from '@/lib/format'
import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'

export const Route = createFileRoute('/p/$project/settings')({
  staticData: { template: true },
  component: ProjectSettings,
})

function ProjectSettings() {
  const { project: id } = Route.useParams()
  const { data: project } = useSuspenseQuery(projectQuery(id))
  const { data: me } = useSuspenseQuery(meQuery())
  const canManage = useCanManageProject(id)
  const navigate = useNavigate()
  const rename = useRenameProject(id)
  const remove = useDeleteProject(id)
  const [displayName, setDisplayName] = useState(project.display_name)
  const [deleting, setDeleting] = useState(false)

  const breadcrumb: BreadcrumbItem[] = [
    { label: project.display_name, to: '/p/$project', params: { project: id } },
    { label: 'Settings' },
  ]

  if (!canManage) {
    return (
      <div className="flex max-w-[640px] flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader breadcrumb={breadcrumb} title="Settings" />
        <p className="m-0 text-muted">Only the project&apos;s owners change its settings.</p>
      </div>
    )
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    rename.mutate(displayName, {
      onSuccess: (saved) => setDisplayName(saved.display_name),
    })
  }

  return (
    <>
      <FormPage
        breadcrumb={breadcrumb}
        title="Settings"
        submitLabel={rename.isPending ? 'Saving…' : 'Save settings'}
        pending={rename.isPending || displayName.trim() === project.display_name}
        error={rename.error}
        cancel={{ to: '/p/$project', params: { project: id } }}
        onSubmit={onSubmit}
      >
        {rename.isSuccess && !rename.isPending && (
          <Banner tone="ok" role="status" className="mb-0" onDismiss={() => rename.reset()}>
            Settings saved.
          </Banner>
        )}
        <FormSection title="General">
          <Field label="Display name">
            <Input
              required
              maxLength={100}
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
            />
          </Field>
          <Details>
            <dt>ID</dt>
            <dd>
              <code>{project.id}</code>
            </dd>
            <dt>Created</dt>
            <dd>{formatDateTime(project.created_at)}</dd>
            <dt>Updated</dt>
            <dd>{formatDateTime(project.updated_at)}</dd>
          </Details>
        </FormSection>
      </FormPage>

      {me.is_platform_admin && (
        <div className="max-w-[640px] px-8 pb-12 max-md:px-4">
          <section className="flex flex-col gap-3 rounded-lg border border-border bg-surface p-5">
            <h2 className="m-0">Delete project</h2>
            <p className="m-0 text-muted">
              This deletes the project here and on the catalog server (Lakekeeper). It cannot be
              undone. Delete its{' '}
              <Link to="/p/$project/catalog" params={{ project: id }}>
                catalogs
              </Link>{' '}
              first.
            </p>
            <div>
              <Button type="button" variant="danger" onClick={() => setDeleting(true)}>
                <Icon name="delete" />
                Delete project
              </Button>
            </div>
          </section>
          <DeleteDialog
            noun="project"
            name={project.display_name}
            remove={remove}
            open={deleting}
            onOpenChange={setDeleting}
            onDeleted={() => void navigate({ to: '/projects' })}
          >
            <p>
              This deletes the project here and on the catalog server (Lakekeeper). It cannot be
              undone. Delete its{' '}
              <Link to="/p/$project/catalog" params={{ project: id }}>
                catalogs
              </Link>{' '}
              first.
            </p>
          </DeleteDialog>
        </div>
      )}
    </>
  )
}
