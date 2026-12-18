import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import type { Job } from '@/api/client'
import { DisplayNameForm } from '@/components/DisplayNameForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { jobQuery, useRenameJob, useUpdateJob } from '@/features/jobs/api'
import { JobFormSections } from '@/features/jobs/JobForm'
import { toJobUpdate } from '@/features/jobs/jobs'
import { useJobForm } from '@/features/jobs/useJobForm'
import { useCanManageProject } from '@/features/projects/api'

export const Route = createFileRoute('/p/$project/jobs/$job/settings')({
  component: JobSettings,
})

function JobSettings() {
  const { project, job: slug } = Route.useParams()
  const { data: job } = useSuspenseQuery(jobQuery(project, slug))
  const canManage = useCanManageProject(project)
  const rename = useRenameJob(project, slug)

  if (!canManage) {
    return <p className="m-0 text-muted">Only the project owners change a job.</p>
  }

  return (
    <div className="flex max-w-[40rem] flex-col gap-4">
      <SettingsForm project={project} job={job} />
      <DisplayNameForm displayName={job.display_name} rename={rename} />
    </div>
  )
}

function SettingsForm({ project, job }: { project: string; job: Job }) {
  const update = useUpdateJob(project, job.slug)
  const form = useJobForm(project, job)

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        update.mutate(toJobUpdate(form.buildValues()))
      }}
      className="flex flex-col gap-4"
    >
      <JobFormSections form={form} />
      {update.isSuccess && !update.isPending && (
        <Banner tone="ok" role="status" className="mb-0" onDismiss={() => update.reset()}>
          Settings saved.
        </Banner>
      )}
      <ErrorMessage error={update.error} />
      <div>
        <Button type="submit" disabled={update.isPending || form.submitDisabled}>
          {update.isPending ? 'Saving…' : 'Save settings'}
        </Button>
      </div>
    </form>
  )
}
