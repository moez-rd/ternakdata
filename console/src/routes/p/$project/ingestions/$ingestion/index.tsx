import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { Details } from '@/components/ui/Details'
import { useConnector } from '@/features/connections/api'
import { ingestionQuery } from '@/features/ingestions/api'
import { ItemsTable, SourceDetails } from '@/features/ingestions/SourceFields'
import { IngestionTarget } from '@/features/ingestions/IngestionTarget'
import { targetText } from '@/features/ingestions/targetText'
import { formatDateTime } from '@/lib/format'
import type { Values } from '@/lib/jsonSchema'

export const Route = createFileRoute('/p/$project/ingestions/$ingestion/')({
  component: IngestionOverview,
})

function IngestionOverview() {
  const { project, ingestion: slug } = Route.useParams()
  const { data: ingestion } = useSuspenseQuery(ingestionQuery(project, slug))
  const connector = useConnector(ingestion.source.kind)
  const source = ingestion.source as Values
  const into = targetText(ingestion)

  return (
    <>
      <Details>
        <dt>Slug</dt>
        <dd>
          <code>{ingestion.slug}</code>
        </dd>
        <dt>From</dt>
        <dd>
          <Link to="/p/$project/connections/$connection" params={{ project, connection: ingestion.connection }}>
            {ingestion.connection}
          </Link>{' '}
          ({connector.title})
        </dd>
        <SourceDetails connector={connector} source={source} />
        <dt>Into</dt>
        <dd>
          <IngestionTarget project={project} ingestion={ingestion} />
        </dd>
        <dt>Created</dt>
        <dd>{formatDateTime(ingestion.created_at)}</dd>
        <dt>Updated</dt>
        <dd>{formatDateTime(ingestion.updated_at)}</dd>
      </Details>
      <ItemsTable connector={connector} source={source} into={into} />
    </>
  )
}
