import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { ingestionQuery, runsQuery } from '@/features/ingestions/api'
import { IngestionFlow } from '@/features/ingestions/IngestionFlow'
import { ItemsTable } from '@/features/ingestions/ItemsTable'

export const Route = createFileRoute('/p/$project/ingestions/$ingestion/')({
  component: IngestionOverview,
})

function IngestionOverview() {
  const { project, ingestion: id } = Route.useParams()
  const { data: ingestion } = useSuspenseQuery(ingestionQuery(project, id))
  const { data: runs } = useQuery(runsQuery(project, id))
  // Empty for Python code, which names its tables itself.
  const count = ingestion.tables.length
  const noun = ingestion.volume ? 'folder' : 'table'

  return (
    <>
      <IngestionFlow
        project={project}
        ingestion={ingestion}
        over={count > 0 ? `${count} ${count === 1 ? noun : `${noun}s`}` : undefined}
      />
      <ItemsTable project={project} ingestion={ingestion} runs={runs} />
    </>
  )
}
