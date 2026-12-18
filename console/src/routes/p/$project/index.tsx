import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { meQuery } from '@/api/me'
import { projectQuery, useRetryProject } from '@/features/projects/api'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Details } from '@/components/ui/Details'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Banner } from '@/components/ui/Banner'
import { PageHeader } from '@/components/PageHeader'
import { StatusBadge } from '@/components/StatusBadge'
import { formatDateTime } from '@/lib/format'

export const Route = createFileRoute('/p/$project/')({
  component: ProjectOverview,
})

function ProjectOverview() {
  const { project: slug } = Route.useParams()
  const { data: project } = useSuspenseQuery(projectQuery(slug))
  const { data: me } = useSuspenseQuery(meQuery())
  const retry = useRetryProject(slug)

  return (
    <>
      <PageHeader
        back={<Link to="/projects">Projects</Link>}
        title={
          <>
            {project.display_name} <StatusBadge status={project.status} />
          </>
        }
      />
      <Card>
        {project.status !== 'active' && (
          <Banner tone="warn">
            <p>
              This project is not ready on the catalog server.
              {project.status_message && <> Last error: {project.status_message}</>}
            </p>
            {me.is_platform_admin && (
              <>
                <Button type="button" disabled={retry.isPending} onClick={() => retry.mutate()}>
                  {retry.isPending ? 'Retrying…' : 'Retry provisioning'}
                </Button>
                <ErrorMessage error={retry.error} />
              </>
            )}
          </Banner>
        )}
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
      </Card>
    </>
  )
}
