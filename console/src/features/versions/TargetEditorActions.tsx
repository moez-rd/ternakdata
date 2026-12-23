import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate } from '@tanstack/react-router'
import { useState, type ReactNode } from 'react'
import type { Run, Workspace } from '@/api/client'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@/components/ui/Menu'
import { ingestionsQuery } from '@/features/ingestions/api'
import { jobsQuery } from '@/features/jobs/api'
import { useCanManageProject } from '@/features/projects/api'
import { useStartTargetRun } from '@/features/runs/api'
import { runName } from '@/features/runs/runs'
import { transformationsQuery } from '@/features/transformations/api'
import { needsValues } from '@/features/transformations/parameters'
import { RunParametersDialog } from '@/features/transformations/RunParametersDialog'
import { changesQuery, versionsQuery } from '@/features/versions/api'
import { fileActions } from '@/features/versions/fileActions'
import { runRefusal } from '@/features/versions/permissions'
import { PublishDialog } from '@/features/versions/PublishDialog'
import {
  editorRunTitle,
  evaluatePublishedCode,
  isMainFileChanged,
  type PublishedTarget,
} from '@/features/versions/publishedTarget'
import type { OpenFileState } from '@/features/workspaces/WorkspaceFileEditor'
import { toast } from '@/lib/toast'

/**
 * What the workspace editor offers for the open file: Run and Publish for the targets it is the
 * main file of (transformations, Python ingestions, jobs), or Create job when there are none.
 * Edits are saved before the file is published or a job made of it. Run checks both the published
 * version and its environment status, and asks for parameter values when required.
 */
export function TargetEditorActions({
  project,
  workspace,
  path,
  file: { unsaved, saveEdits },
}: {
  project: string
  workspace: Workspace
  path: string
  file: OpenFileState
}) {
  const { data: transformations } = useQuery(transformationsQuery(project))
  const { data: ingestions } = useQuery(ingestionsQuery(project))
  const { data: jobs } = useQuery(jobsQuery(project))
  const isOwner = useCanManageProject(project)
  const navigate = useNavigate()
  const [publishing, setPublishing] = useState<PublishedTarget | null>(null)
  const [asking, setAsking] = useState<PublishedTarget | null>(null)
  const { targets, publishable, createJob } = fileActions({
    project,
    workspace,
    path,
    transformations,
    ingestions,
    jobs,
    isOwner,
  })

  async function publish(target: PublishedTarget) {
    if (await saveEdits()) {
      setPublishing(target)
    }
  }

  async function openJobForm() {
    if (await saveEdits()) {
      void navigate({
        to: '/p/$project/jobs/new',
        params: { project },
        search: { workspace: workspace.id, file: path },
        // Nothing is left to save.
        ignoreBlocker: true,
      })
    }
  }

  if (createJob) {
    return (
      <Button type="button" size="sm" variant="quiet" onClick={() => void openJobForm()}>
        <Icon name="jobs" />
        Create job
      </Button>
    )
  }
  if (targets.length === 0) {
    return null
  }
  const areJobs = targets.every(isJob)
  return (
    <>
      {targets.length === 1 ? (
        <>
          {publishable.map((target) => (
            <Button
              key={target.owner.id}
              type="button"
              size="sm"
              variant="quiet"
              title={isJob(target) ? `Publish ${target.displayName}` : undefined}
              onClick={() => void publish(target)}
            >
              <Icon name="upload" />
              <span>Publish{isJob(target) && <JobName target={target} />}</span>
            </Button>
          ))}
          <TargetRunButton target={targets[0]} unsaved={unsaved} onAsk={setAsking} />
        </>
      ) : (
        <Menu>
          <MenuTrigger render={<Button type="button" size="sm" variant="quiet" />}>
            <Icon name={areJobs ? 'jobs' : 'transformations'} />
            {targets.length} {areJobs ? 'jobs' : 'targets'}
          </MenuTrigger>
          <MenuContent align="end" className="max-w-[var(--available-width)] min-w-56">
            {targets.map((target) => (
              <TargetRunItem
                key={`${target.owner.family}:${target.owner.id}`}
                target={target}
                unsaved={unsaved}
                onAsk={setAsking}
              />
            ))}
            {publishable.map((target) => (
              <MenuItem
                key={`publish-${target.owner.family}:${target.owner.id}`}
                onClick={() => void publish(target)}
              >
                <Icon name="upload" />
                Publish {target.displayName}
              </MenuItem>
            ))}
          </MenuContent>
        </Menu>
      )}
      {asking && <RunWithValues target={asking} onClose={() => setAsking(null)} />}
      {publishing && (
        <PublishDialog
          owner={publishing.owner}
          label={publishing.displayName}
          hasOpenEdits={false}
          open
          onOpenChange={(open) => !open && setPublishing(null)}
        />
      )}
    </>
  )
}

const isJob = ({ owner }: PublishedTarget) => owner.family === 'jobs'

/** The job's name in a button, cut off when long. */
function JobName({ target }: { target: PublishedTarget }): ReactNode {
  return (
    <>
      {' '}
      <span className="inline-block max-w-40 truncate align-bottom">{target.displayName}</span>
    </>
  )
}

interface RunProps {
  target: PublishedTarget
  /** Whether the open file has edits not saved. */
  unsaved: boolean
  onAsk: (target: PublishedTarget) => void
}

function useEditorTargetRun({ target, unsaved, onAsk }: RunProps) {
  const start = useStartTargetRun(target.owner)
  const versions = useQuery({
    ...versionsQuery(target.owner),
    enabled: target.publishedVersion !== null,
  })
  const code = evaluatePublishedCode({
    published: true,
    current: target.publishedVersion,
    versions: versions.data,
    label: target.displayName,
  })
  const refusal = runRefusal(target.access, target.parameters)
  const changes = useQuery({
    ...changesQuery(target.owner),
    enabled: isJob(target) && target.publishedVersion !== null,
  })
  const changed =
    isJob(target) &&
    target.publishedVersion !== null &&
    (unsaved || (changes.data !== undefined && isMainFileChanged(target, changes.data)))

  return {
    changed,
    disabled: start.isPending || code.unrunnable || refusal !== undefined,
    title: editorRunTitle(target, code, refusal, changed),
    run: () =>
      needsValues([...target.parameters])
        ? onAsk(target)
        : start.mutate(undefined, {
            onSuccess: (run) => toastStarted(target, run, changed),
            onError: (error) =>
              toast.add({
                type: 'error',
                title: `${target.displayName} did not start`,
                description: error.message,
              }),
          }),
  }
}

function toastStarted(target: PublishedTarget, run: Run, changed = false) {
  toast.add({
    type: 'info',
    title: <Started target={target} run={run} />,
    description: changed ? 'It runs without what changed since.' : undefined,
  })
}

/** Asks for a transformation's parameter values, then runs it. */
function RunWithValues({ target, onClose }: { target: PublishedTarget; onClose: () => void }) {
  const start = useStartTargetRun(target.owner)
  return (
    <RunParametersDialog
      label={target.displayName}
      parameters={[...target.parameters]}
      open
      onOpenChange={(open) => !open && onClose()}
      pending={start.isPending}
      error={start.error}
      onRun={(values) =>
        start.mutate(
          { parameters: values },
          {
            onSuccess: (run) => {
              onClose()
              toastStarted(target, run)
            },
          },
        )
      }
    />
  )
}

/** Said by Run when the file is not as published: its edits do not run. */
const AS_PUBLISHED = ' as published'

function TargetRunButton(props: RunProps) {
  const { target } = props
  const { changed, disabled, title, run } = useEditorTargetRun(props)
  return (
    <Button type="button" size="sm" variant="quiet" disabled={disabled} title={title} onClick={run}>
      <Icon name="play" />
      <span>
        Run{isJob(target) && <JobName target={target} />}
        {changed && AS_PUBLISHED}
      </span>
    </Button>
  )
}

function TargetRunItem(props: RunProps) {
  const { target } = props
  const { changed, disabled, title, run } = useEditorTargetRun(props)
  return (
    <MenuItem disabled={disabled} title={title} onClick={run}>
      <Icon name="play" />
      Run {target.displayName}
      {changed && AS_PUBLISHED}
    </MenuItem>
  )
}

function Started({ target, run }: { target: PublishedTarget; run: Run }) {
  return (
    <>
      Started{' '}
      <Link
        to="/p/$project/runs/$run"
        params={{ project: target.owner.project, run: run.id }}
      >
        run {runName(run)}
      </Link>{' '}
      of {target.displayName}, version {run.code_version ?? target.publishedVersion}.
    </>
  )
}
