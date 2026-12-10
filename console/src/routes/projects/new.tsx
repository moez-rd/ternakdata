import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { meQuery } from '../../api/me'
import { useCreateProject } from '../../api/projects'
import { Button } from '../../components/Button'
import { Card } from '../../components/Card'
import { ErrorMessage } from '../../components/ErrorMessage'
import { PageHeader } from '../../components/PageHeader'
import { SLUG_PATTERN, slugify } from '../../lib/slug'
import { buttonStyles } from '../../lib/styles'

export const Route = createFileRoute('/projects/new')({
  loader: ({ context }) => context.queryClient.ensureQueryData(meQuery()),
  component: NewProjectPage,
})

function NewProjectPage() {
  const { data: me } = useSuspenseQuery(meQuery())

  return (
    <>
      <PageHeader back={<Link to="/projects">Projects</Link>} title="New project" />
      {me.is_platform_admin ? (
        <CreateProjectForm />
      ) : (
        <p className="text-muted">Only platform admins create projects.</p>
      )}
    </>
  )
}

function CreateProjectForm() {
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
        onSuccess: (project) => navigate({ to: '/p/$project', params: { project: project.slug } }),
      },
    )
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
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
          3 to 40 lowercase letters, digits or hyphens, starting with a letter. It cannot be changed
          later.
        </small>
      </label>
      <ErrorMessage error={createProject.error} />
      <div className="mb-2 flex items-center gap-4">
        <Button type="submit" disabled={createProject.isPending}>
          {createProject.isPending ? 'Creating…' : 'Create project'}
        </Button>
        <Link to="/projects" className={buttonStyles('quiet')}>
          Cancel
        </Link>
      </div>
    </Card>
  )
}
