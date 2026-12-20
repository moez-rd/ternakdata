import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { EmptyState } from '@/components/ui/EmptyState'
import { transformationQuery, useCodeSource } from '@/features/transformations/api'
import { Versions } from '@/features/versions/Versions'

export const Route = createFileRoute('/p/$project/transformations/$transformation/versions')({
  component: TransformationVersions,
})

function TransformationVersions() {
  const { project, transformation: slug } = Route.useParams()
  const { data: transformation } = useSuspenseQuery(transformationQuery(project, slug))
  const source = useCodeSource(transformation.code.kind)

  if (!source.published) {
    return (
      <EmptyState title="No versions">
        Runs take the code from {source.title} as it is. Only code from a workspace is published
        in versions.
      </EmptyState>
    )
  }
  return (
    <Versions
      owner={{ project, family: 'transformations', slug }}
      current={transformation.published_version}
    />
  )
}
