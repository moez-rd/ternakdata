import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useState } from 'react'
import type { Run } from '@/api/client'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@/components/ui/Menu'
import { ingestionsQuery } from '@/features/ingestions/api'
import { useCanManageProject } from '@/features/projects/api'
import { useStartTargetRun } from '@/features/runs/api'
import { runName } from '@/features/runs/runs'
import { transformationsQuery } from '@/features/transformations/api'
import { needsValues } from '@/features/transformations/parameters'
import { RunParametersDialog } from '@/features/transformations/RunParametersDialog'
import { versionsQuery } from '@/features/versions/api'
import { canPublish, runRefusal } from '@/features/versions/permissions'
import { PublishDialog } from '@/features/versions/PublishDialog'
import {
  editorRunTitle,
  evaluatePublishedCode,
  targetsForWorkspaceFile,
  type PublishedTarget,
} from '@/features/versions/publishedTarget'
import { toast } from '@/lib/toast'

/**
 * Run and Publish controls in the workspace editor for any shared file that is the main file
 * of published targets (transformations or Python ingestions). Run checks both the published
 * version and its environment status, and asks for parameter values when required.
 */
export function TargetEditorActions({
  project,
  workspace,
  path,
}: {
  project: string
  /** The id of the shared workspace the file is in. */
  workspace: string
  path: string
}) {
  const { data: transformations } = useQuery(transformationsQuery(project))
  const { data: ingestions } = useQuery(ingestionsQuery(project))
  const canManage = useCanManageProject(project)
  const [publishing, setPublishing] = useState<PublishedTarget | null>(null)
  const [asking, setAsking] = useState<PublishedTarget | null>(null)
  const matches = targetsForWorkspaceFile(
    project,
    workspace,
    path,
    transformations ?? [],
    ingestions ?? [],
  )

  const publishable = matches.filter((target) =>
    canPublish(target.owner.family, target.access, canManage),
  )

  if (matches.length === 0) {
    return null
  }
  return (
    <>
      {matches.length === 1 ? (
        <>
          {publishable.length > 0 && (
            <Button type="button" size="sm" variant="quiet" onClick={() => setPublishing(matches[0])}>
              <Icon name="upload" />
              Publish
            </Button>
          )}
          <TargetRunButton target={matches[0]} onAsk={setAsking} />
        </>
      ) : (
        <Menu>
          <MenuTrigger render={<Button type="button" size="sm" variant="quiet" />}>
            <Icon name="transformations" />
            {matches.length} targets
          </MenuTrigger>
          <MenuContent align="end" className="min-w-56">
            {matches.map((target) => (
              <TargetRunItem
                key={`${target.owner.family}:${target.owner.id}`}
                target={target}
                onAsk={setAsking}
              />
            ))}
            {publishable.map((target) => (
              <MenuItem
                key={`publish-${target.owner.family}:${target.owner.id}`}
                onClick={() => setPublishing(target)}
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
          open
          onOpenChange={(open) => !open && setPublishing(null)}
        />
      )}
    </>
  )
}

type Ask = (target: PublishedTarget) => void

function useEditorTargetRun(target: PublishedTarget, onAsk: Ask) {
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

  return {
    disabled: start.isPending || code.unrunnable || refusal !== undefined,
    title: editorRunTitle(target, code, refusal),
    run: () =>
      needsValues([...target.parameters])
        ? onAsk(target)
        : start.mutate(undefined, {
            onSuccess: (run) => toastStarted(target, run),
            onError: (error) =>
              toast.add({
                type: 'error',
                title: `${target.displayName} did not start`,
                description: error.message,
              }),
          }),
  }
}

function toastStarted(target: PublishedTarget, run: Run) {
  toast.add({ type: 'info', title: <Started target={target} run={run} /> })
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

function TargetRunButton({ target, onAsk }: { target: PublishedTarget; onAsk: Ask }) {
  const { disabled, title, run } = useEditorTargetRun(target, onAsk)
  return (
    <Button type="button" size="sm" variant="quiet" disabled={disabled} title={title} onClick={run}>
      <Icon name="play" />
      Run
    </Button>
  )
}

function TargetRunItem({ target, onAsk }: { target: PublishedTarget; onAsk: Ask }) {
  const { disabled, title, run } = useEditorTargetRun(target, onAsk)
  return (
    <MenuItem disabled={disabled} title={title} onClick={run}>
      <Icon name="play" />
      Run {target.displayName}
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
