import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import type { ReactNode } from 'react'
import type { Ingestion } from '@/api/client'
import { Details } from '@/components/ui/Details'
import { useSourceConnector } from '@/features/connections/api'
import { ingestionQuery } from '@/features/ingestions/api'
import { IngestionFrom } from '@/features/ingestions/IngestionFrom'
import { IngestionTarget } from '@/features/ingestions/IngestionTarget'
import { PythonSourceDetails } from '@/features/ingestions/PythonSourceFields'
import { ItemsTable, SourceDetails } from '@/features/ingestions/SourceFields'
import { targetText } from '@/features/ingestions/targetText'
import { formatDateTime } from '@/lib/format'
import type { Values } from '@/lib/jsonSchema'

export const Route = createFileRoute('/p/$project/ingestions/$ingestion/')({
  component: IngestionOverview,
})

function IngestionOverview() {
  const { project, ingestion: slug } = Route.useParams()
  const { data: ingestion } = useSuspenseQuery(ingestionQuery(project, slug))
  const source = ingestion.source

  return source.kind === 'python' ? (
    <Overview project={project} ingestion={ingestion}>
      <PythonSourceDetails project={project} source={source} />
      <dt>Published version</dt>
      <dd>{ingestion.published_version ?? <span className="text-muted">None yet</span>}</dd>
    </Overview>
  ) : (
    <ConnectorOverview project={project} ingestion={ingestion} />
  )
}

function ConnectorOverview({ project, ingestion }: { project: string; ingestion: Ingestion }) {
  const connector = useSourceConnector(ingestion.source.kind)
  const source = ingestion.source as Values
  return (
    <>
      <Overview project={project} ingestion={ingestion} title={connector.title}>
        <SourceDetails connector={connector} source={source} />
      </Overview>
      <ItemsTable connector={connector} source={source} into={targetText(ingestion)} />
    </>
  )
}

/** Its details, with those of its source as `children`. */
function Overview({
  project,
  ingestion,
  title,
  children,
}: {
  project: string
  ingestion: Ingestion
  title?: string
  children: ReactNode
}) {
  return (
    <Details>
      <dt>Slug</dt>
      <dd>
        <code>{ingestion.slug}</code>
      </dd>
      <dt>From</dt>
      <dd>
        <IngestionFrom project={project} ingestion={ingestion} title={title} />
      </dd>
      {children}
      <dt>Into</dt>
      <dd>
        <IngestionTarget project={project} ingestion={ingestion} />
      </dd>
      <dt>Created</dt>
      <dd>{formatDateTime(ingestion.created_at)}</dd>
      <dt>Updated</dt>
      <dd>{formatDateTime(ingestion.updated_at)}</dd>
    </Details>
  )
}
