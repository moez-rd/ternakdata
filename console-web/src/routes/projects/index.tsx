import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { meQuery } from '../../api/me'
import { projectsQuery, useCreateProject } from '../../api/projects'
import { ErrorMessage } from '../../components/ErrorMessage'
import { StatusBadge } from '../../components/StatusBadge'
import { formatDateTime } from '../../lib/format'

export const Route = createFileRoute('/projects/')({
  loader: ({ context }) =>
    Promise.all([
      context.queryClient.ensureQueryData(projectsQuery()),
      context.queryClient.ensureQueryData(meQuery()),
    ]),
  component: ProjectsPage,
})

function ProjectsPage() {
  const { data: projects } = useSuspenseQuery(projectsQuery())
  const { data: me } = useSuspenseQuery(meQuery())

  return (
    <>
      <h1>Projects</h1>
      {projects.length === 0 ? (
        <p className="muted">
          {me.is_platform_admin
            ? 'No projects yet. Create the first one below.'
            : 'You are not in any project yet. Ask a project owner or a platform admin to add you.'}
        </p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Slug</th>
              <th>Status</th>
              <th>Created</th>
            </tr>
          </thead>
          <tbody>
            {projects.map((project) => (
              <tr key={project.id}>
                <td>
                  <Link to="/p/$project" params={{ project: project.slug }}>
                    {project.display_name}
                  </Link>
                </td>
                <td>
                  <code>{project.slug}</code>
                </td>
                <td>
                  <StatusBadge status={project.status} />
                </td>
                <td>{formatDateTime(project.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {me.is_platform_admin && <CreateProjectForm />}
    </>
  )
}

/** Same rule as SLUG_PATTERN in the control plane. Hyphen escaped for the `v` flag. */
const SLUG_PATTERN = '[a-z][a-z0-9\\-]{1,38}[a-z0-9]'

/** Suggests a slug from the display name: "Sales Team 2" becomes "sales-team-2". */
function slugify(name: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^[^a-z]+/, '')
    .slice(0, 40)
    .replace(/-+$/, '')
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
      { onSuccess: (project) => navigate({ to: '/p/$project', params: { project: project.slug } }) },
    )
  }

  return (
    <form className="card" onSubmit={onSubmit}>
      <h2>New project</h2>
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
        <small className="muted">
          3 to 40 lowercase letters, digits or hyphens, starting with a letter. It cannot be
          changed later.
        </small>
      </label>
      <ErrorMessage error={createProject.error} />
      <button type="submit" disabled={createProject.isPending}>
        {createProject.isPending ? 'Creating…' : 'Create project'}
      </button>
    </form>
  )
}
