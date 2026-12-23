import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { EmptyState } from '@/components/ui/EmptyState'
import { jobQuery } from '@/features/jobs/api'
import { hasVersions } from '@/features/jobs/jobActions'
import { Versions } from '@/features/versions/Versions'

export const Route = createFileRoute('/p/$project/jobs/$job/versions')({
  component: JobVersions,
})

function JobVersions() {
  const { project, job: id } = Route.useParams()
  const { data: job } = useSuspenseQuery(jobQuery(project, id))

  if (!job.script || !hasVersions(job)) {
    return (
      <EmptyState title="No versions">
        {job.script
          ? 'Each run takes the latest commit from Git. Only code from a workspace is published in versions.'
          : `The job runs ${job.target.display_name}, which is changed on its own page.`}
      </EmptyState>
    )
  }
  return (
    <Versions
      owner={{ project, family: 'jobs', id }}
      current={job.script.published_version}
    />
  )
}
