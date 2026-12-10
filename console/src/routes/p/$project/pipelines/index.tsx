import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useCanManageProject } from '../../../../api/members'
import { pipelinesQuery } from '../../../../api/pipelines'
import { Icon } from '../../../../components/Icon'
import { PageHeader } from '../../../../components/PageHeader'
import { buttonStyles } from '../../../../lib/styles'
import { sourceNames } from '../../../../lib/tables'

export const Route = createFileRoute('/p/$project/pipelines/')({
  loader: ({ context, params }) =>
    context.queryClient.ensureQueryData(pipelinesQuery(params.project)),
  component: PipelinesPage,
})

function PipelinesPage() {
  const { project: projectSlug } = Route.useParams()
  const { data: pipelines } = useSuspenseQuery(pipelinesQuery(projectSlug))
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <PageHeader
        title="Pipelines"
        action={
          canManage && (
            <Link to="/p/$project/pipelines/new" params={{ project: projectSlug }} className={buttonStyles()}>
              <Icon name="plus" />
              New pipeline
            </Link>
          )
        }
      />
      <p className="text-muted">
        A pipeline copies tables from a connection's database into a namespace of a catalog.
        Every member can run it; the owners decide what it copies.
      </p>
      {pipelines.length === 0 ? (
        <p className="text-muted">
          No pipelines yet
          {canManage ? '.' : '. The project owners create them.'}
        </p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>From</th>
              <th>Into</th>
              <th>Tables</th>
            </tr>
          </thead>
          <tbody>
            {pipelines.map((pipeline) => (
              <tr key={pipeline.id}>
                <td>
                  <Link
                    to="/p/$project/pipelines/$pipeline"
                    params={{ project: projectSlug, pipeline: pipeline.slug }}
                  >
                    {pipeline.display_name}
                  </Link>
                </td>
                <td>
                  <code>
                    {pipeline.source.kind === 'postgres'
                      ? `${pipeline.connection}.${pipeline.source.db_schema}`
                      : pipeline.connection}
                  </code>
                </td>
                <td>
                  <code>
                    {pipeline.catalog}.{pipeline.namespace}
                  </code>
                </td>
                <td>{sourceNames(pipeline.source).join(', ')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
