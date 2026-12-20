import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { EmptyState } from '@/components/ui/EmptyState'
import { ingestionQuery } from '@/features/ingestions/api'
import { Versions } from '@/features/versions/Versions'

export const Route = createFileRoute('/p/$project/ingestions/$ingestion/versions')({
  component: IngestionVersions,
})

function IngestionVersions() {
  const { project, ingestion: slug } = Route.useParams()
  const { data: ingestion } = useSuspenseQuery(ingestionQuery(project, slug))

  if (ingestion.source.kind !== 'python') {
    return (
      <EmptyState title="No versions">
        Only the code of a Python ingestion is published in versions.
      </EmptyState>
    )
  }
  return (
    <Versions owner={{ project, family: 'ingestions', slug }} current={ingestion.published_version} />
  )
}
