import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { useState, type FormEvent } from 'react'
import { useCanManageProject } from '@/features/projects/api'
import { useCreateWorkspace, WORKSPACE_NAME_PATTERN, workspaceSlug } from '@/features/workspaces/api'
import { ErrorMessage } from '@/components/ErrorMessage'
import { PageHeader } from '@/components/PageHeader'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'

export const Route = createFileRoute('/p/$project/workspaces/new')({
  component: NewWorkspacePage,
})

function NewWorkspacePage() {
  const { project } = Route.useParams()
  const canManage = useCanManageProject(project)
  const navigate = useNavigate()
  const create = useCreateWorkspace(project)
  const [name, setName] = useState('')

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    create.mutate(name, {
      onSuccess: (workspace) =>
        navigate({
          to: '/p/$project/workspaces/$workspace',
          params: { project, workspace: workspaceSlug(workspace) },
        }),
    })
  }

  return (
    <>
      <PageHeader
        back={
          <Link to="/p/$project/workspaces" params={{ project }}>
            Workspaces
          </Link>
        }
        title="New workspace"
      />
      {canManage ? (
        <Card as="form" onSubmit={onSubmit}>
          <label>
            Name
            <input
              required
              autoFocus
              pattern={WORKSPACE_NAME_PATTERN}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
            <small className="text-muted">
              Lowercase letters, digits, <code>-</code> and <code>_</code>. Every member of the
              project reads and writes its files.
            </small>
          </label>
          <ErrorMessage error={create.error} />
          <Button type="submit" disabled={create.isPending}>
            {create.isPending ? 'Creating…' : 'Create workspace'}
          </Button>
        </Card>
      ) : (
        <p className="text-muted">Only the project owners create shared workspaces.</p>
      )}
    </>
  )
}
