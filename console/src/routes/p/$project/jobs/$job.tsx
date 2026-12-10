import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link, notFound, useNavigate } from '@tanstack/react-router'
import { useState } from 'react'
import { ApiError, type Job } from '../../../../api/client'
import {
  jobQuery,
  jobRunsQuery,
  useCancelJobRun,
  useDeleteJob,
  useRenameJob,
  useStartJobRun,
  useUpdateJob,
} from '../../../../api/jobs'
import { useCanManageProject } from '../../../../api/members'
import { pipelinesQuery } from '../../../../api/pipelines'
import { isQueued } from '../../../../api/runs'
import { transformationsQuery } from '../../../../api/transformations'
import { Button } from '../../../../components/Button'
import { Card } from '../../../../components/Card'
import { DeleteForm } from '../../../../components/DeleteForm'
import { Details } from '../../../../components/Details'
import { DisplayNameForm } from '../../../../components/DisplayNameForm'
import { ErrorMessage } from '../../../../components/ErrorMessage'
import { Icon } from '../../../../components/Icon'
import { JobForm } from '../../../../components/JobForm'
import { NoOrchestrator } from '../../../../components/NoOrchestrator'
import { RunLog } from '../../../../components/RunLog'
import { RunOrigin } from '../../../../components/RunOrigin'
import { RunStatusCell } from '../../../../components/RunStatusCell'
import { formatDateTime, formatDuration } from '../../../../lib/format'
import { describeRetries, describeTrigger, toJobUpdate } from '../../../../lib/jobs'
import { describeParameters, nodeSummary } from '../../../../lib/runs'
import { badgeStyles } from '../../../../lib/styles'

export const Route = createFileRoute('/p/$project/jobs/$job')({
  loader: async ({ context, params }) => {
    try {
      await Promise.all([
        context.queryClient.ensureQueryData(jobQuery(params.project, params.job)),
        // For the form: the targets a trigger may name.
        context.queryClient.ensureQueryData(pipelinesQuery(params.project)),
        context.queryClient.ensureQueryData(transformationsQuery(params.project)),
      ])
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        throw notFound()
      }
      throw error
    }
  },
  notFoundComponent: JobNotFound,
  component: JobPage,
})

function JobPage() {
  const { project: projectSlug, job: slug } = Route.useParams()
  const { data: job } = useSuspenseQuery(jobQuery(projectSlug, slug))
  const navigate = useNavigate()
  const rename = useRenameJob(projectSlug, slug)
  const remove = useDeleteJob(projectSlug, slug)
  const canManage = useCanManageProject(projectSlug)

  return (
    <>
      <JobDetails projectSlug={projectSlug} job={job} canManage={canManage} />
      <RunsCard projectSlug={projectSlug} job={job} />
      {canManage && (
        <>
          <SettingsCard projectSlug={projectSlug} job={job} />
          <DisplayNameForm displayName={job.display_name} rename={rename} />
          <DeleteForm
            noun="job"
            slug={slug}
            remove={remove}
            onDeleted={() => navigate({ to: '/p/$project/jobs', params: { project: projectSlug } })}
          >
            <p>
              This deletes the job: its triggers stop and its runs that still wait are
              cancelled. Its runs stay in the history of its {job.target.kind}.
            </p>
          </DeleteForm>
        </>
      )}
    </>
  )
}

function JobDetails({
  projectSlug,
  job,
  canManage,
}: {
  projectSlug: string
  job: Job
  canManage: boolean
}) {
  const update = useUpdateJob(projectSlug, job.slug)
  const does = describeParameters(job.parameters)

  return (
    <Card>
      <h2>
        {job.display_name}{' '}
        {!job.enabled && <span className={badgeStyles('neutral')}>disabled</span>}
      </h2>
      <Details>
        <dt>Runs</dt>
        <dd>
          {job.target.kind === 'pipeline' ? (
            <Link
              to="/p/$project/pipelines/$pipeline"
              params={{ project: projectSlug, pipeline: job.target.slug }}
            >
              pipeline {job.target.slug}
            </Link>
          ) : (
            <Link
              to="/p/$project/transformations/$transformation"
              params={{ project: projectSlug, transformation: job.target.slug }}
            >
              transformation {job.target.slug}
            </Link>
          )}
          {does ? (
            <>
              : <code>{does}</code>
            </>
          ) : (
            ', all its tables'
          )}
        </dd>
        <dt>When</dt>
        <dd>
          {job.triggers.length === 0 ? (
            <span className="text-muted">only when someone starts it</span>
          ) : (
            job.triggers.map((trigger, index) => (
              <div key={index}>
                {describeTrigger(trigger)}
                {trigger.kind === 'schedule' &&
                  job.enabled &&
                  (trigger.next_run_at ? (
                    <span className="text-muted">, next {formatDateTime(trigger.next_run_at)}</span>
                  ) : (
                    <span className="text-muted">, next time not worked out yet</span>
                  ))}
              </div>
            ))
          )}
        </dd>
        <dt>Tries again</dt>
        <dd>{describeRetries(job)}</dd>
        <dt>Created</dt>
        <dd>{formatDateTime(job.created_at)}</dd>
        <dt>Updated</dt>
        <dd>{formatDateTime(job.updated_at)}</dd>
      </Details>
      {canManage && (
        <div className="mt-4 mb-2 flex items-center gap-4">
          <Button
            type="button"
            variant="quiet"
            disabled={update.isPending}
            onClick={() => update.mutate({ enabled: !job.enabled })}
          >
            {job.enabled ? 'Disable' : 'Enable'}
          </Button>
          <span className="text-muted">
            {job.enabled
              ? 'Disabling stops its triggers and cancels its runs that wait.'
              : 'Enabling starts its schedules again from now.'}
          </span>
          <ErrorMessage error={update.error} />
        </div>
      )}
    </Card>
  )
}

function RunsCard({ projectSlug, job }: { projectSlug: string; job: Job }) {
  // Not in the loader: the page shows without waiting for the history.
  const runs = useQuery(jobRunsQuery(projectSlug, job.slug))
  const start = useStartJobRun(projectSlug, job.slug)
  const cancel = useCancelJobRun(projectSlug, job.slug)
  const waiting = runs.data?.some(isQueued) ?? false
  // The run whose log is shown: the one picked, or else the latest.
  const [picked, setPicked] = useState<string | null>(null)
  const shown = runs.data?.find((run) => run.id === picked) ?? runs.data?.[0]

  return (
    <Card>
      <h2>Runs</h2>
      <div className="mb-2 flex items-center gap-4">
        <Button
          type="button"
          disabled={start.isPending || waiting}
          onClick={() => start.mutate(undefined, { onSuccess: () => setPicked(null) })}
        >
          <Icon name="play" />
          {waiting ? 'Queued…' : 'Run now'}
        </Button>
        <ErrorMessage error={start.error} />
        <ErrorMessage error={cancel.error} />
      </div>
      <NoOrchestrator when={waiting || (job.enabled && job.triggers.length > 0)} />
      <ErrorMessage error={runs.error} />
      {runs.data &&
        (runs.data.length === 0 ? (
          <p className="text-muted">Not run yet.</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Status</th>
                <th>Started</th>
                <th>Took</th>
                <th>Result</th>
              </tr>
            </thead>
            <tbody>
              {runs.data.map((run) => (
                <tr key={run.id} className={run.id === shown?.id ? 'bg-bg' : undefined}>
                  <td>
                    <RunStatusCell
                      run={run}
                      onCancel={(runId) => cancel.mutate(runId)}
                      cancelling={cancel.isPending}
                    />
                  </td>
                  <td>
                    <Button
                      type="button"
                      variant="link"
                      onClick={() => setPicked(run.id)}
                    >
                      {formatDateTime(run.started_at ?? run.created_at)}
                    </Button>
                    <RunOrigin project={projectSlug} run={run} />
                  </td>
                  <td>
                    {run.started_at && run.finished_at
                      ? formatDuration(run.started_at, run.finished_at)
                      : '—'}
                  </td>
                  <td>
                    {run.tables?.map((table) => `${table.name} ${table.rows}`).join(', ')}
                    {nodeSummary(run)}
                    {run.error && <span className="text-danger">{run.error}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ))}
      {shown && <RunLog project={projectSlug} run={shown} />}
    </Card>
  )
}

function SettingsCard({ projectSlug, job }: { projectSlug: string; job: Job }) {
  const update = useUpdateJob(projectSlug, job.slug)
  const [editing, setEditing] = useState(false)

  if (!editing) {
    return (
      <Card>
        <h2>Settings</h2>
        <p className="text-muted">
          Change what each run does, when the job runs, and how often a failed run is tried
          again. A schedule left as it is keeps its next time.
        </p>
        <Button type="button" onClick={() => setEditing(true)}>
          Change settings
        </Button>
      </Card>
    )
  }

  return (
    <Card>
      <h2>Settings</h2>
      <JobForm
        projectSlug={projectSlug}
        job={job}
        pending={update.isPending}
        error={update.error}
        submitLabel="Save settings"
        onSubmit={(values) =>
          update.mutate(toJobUpdate(values), { onSuccess: () => setEditing(false) })
        }
        onCancel={() => {
          update.reset()
          setEditing(false)
        }}
      />
    </Card>
  )
}

function JobNotFound() {
  const { project: projectSlug, job: slug } = Route.useParams()

  return (
    <Card>
      <h2>Job not found</h2>
      <p>
        There is no job with the slug <code>{slug}</code> in this project.
      </p>
      <Link to="/p/$project/jobs" params={{ project: projectSlug }}>
        Back to jobs
      </Link>
    </Card>
  )
}
