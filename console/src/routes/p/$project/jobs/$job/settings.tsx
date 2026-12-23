import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { useState } from 'react'
import type { Job } from '@/api/client'
import { DisplayNameForm } from '@/components/DisplayNameForm'
import { ErrorMessage } from '@/components/ErrorMessage'
import { FormSection } from '@/components/templates/FormPage'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Checkbox } from '@/components/ui/Checkbox'
import { jobQuery, useRenameJob, useUpdateJob } from '@/features/jobs/api'
import { EachRunFields, RetryFields, TriggerFields } from '@/features/jobs/JobFields'
import { eachRunOf, planOf, updateOf } from '@/features/jobs/jobForm'
import { targetKeyOf } from '@/features/jobs/jobs'
import { useJobTargets } from '@/features/jobs/useJobTargets'
import { useCanManageProject } from '@/features/projects/api'

export const Route = createFileRoute('/p/$project/jobs/$job/settings')({
  component: JobSettings,
})

function JobSettings() {
  const { project, job: id } = Route.useParams()
  const { data: job } = useSuspenseQuery(jobQuery(project, id))
  const canManage = useCanManageProject(project)
  const rename = useRenameJob(project, id)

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
  const update = useUpdateJob(project, job.id)
  const { ingestions, transformations, upstreams } = useJobTargets(project, job.id)
  const ingestion = ingestions.find(({ id }) => id === job.target.id)
  const transformation = transformations.find(({ id }) => id === job.target.id)
  const target = ingestion ? { ingestion } : transformation ? { transformation } : null
  const targetKind = ingestion ? 'ingestion' : (transformation?.kind ?? null)
  const [each, setEach] = useState(() => eachRunOf(job, transformation))
  const [plan, setPlan] = useState(() => planOf(job))
  const [enabled, setEnabled] = useState(job.enabled)
  // The page's menu enables and disables the job too.
  const [savedEnabled, setSavedEnabled] = useState(job.enabled)
  if (job.enabled !== savedEnabled) {
    setSavedEnabled(job.enabled)
    setEnabled(job.enabled)
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        update.mutate(updateOf({ ...plan, enabled }, each, targetKind))
      }}
      className="flex flex-col gap-4"
    >
      {target && (
        <FormSection title="Each run">
          <EachRunFields
            target={target}
            value={each}
            onChange={(changed) => setEach({ ...each, ...changed })}
          />
        </FormSection>
      )}
      <FormSection title="When it runs">
        <TriggerFields
          triggers={plan.triggers}
          upstreams={upstreams}
          target={targetKeyOf(job.target)}
          onChange={(triggers) => setPlan({ ...plan, triggers })}
        />
      </FormSection>
      <FormSection title="When a run fails">
        <RetryFields value={plan} onChange={(changed) => setPlan({ ...plan, ...changed })} />
        <Checkbox checked={enabled} onCheckedChange={setEnabled}>
          Enabled: its triggers fire and its failed runs are tried again
        </Checkbox>
      </FormSection>
      {update.isSuccess && !update.isPending && (
        <Banner tone="ok" role="status" className="mb-0" onDismiss={() => update.reset()}>
          Settings saved.
        </Banner>
      )}
      <ErrorMessage error={update.error} />
      <div>
        <Button type="submit" disabled={update.isPending || each.tables?.length === 0}>
          {update.isPending ? 'Saving…' : 'Save settings'}
        </Button>
      </div>
    </form>
  )
}
