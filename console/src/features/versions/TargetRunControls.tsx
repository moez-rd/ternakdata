import { Link } from '@tanstack/react-router'
import type { ReactNode } from 'react'
import type { Run } from '@/api/client'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { NoOrchestrator } from '@/features/runs/NoOrchestrator'
import { runName } from '@/features/runs/runs'
import { PublishDialog } from '@/features/versions/PublishDialog'
import type {
  PublishedCodeState,
  VersionOwner,
} from '@/features/versions/publishedTarget'

/** Header Publish and Run controls for a target detail route. */
export function TargetRunActions({
  published,
  canManage,
  waiting,
  disabled,
  title,
  onPublish,
  onRun,
}: {
  published: boolean
  canManage: boolean
  waiting: boolean
  disabled: boolean
  title?: string
  onPublish: () => void
  onRun: () => void
}) {
  return (
    <>
      {published && canManage && (
        <Button type="button" variant="quiet" onClick={onPublish}>
          <Icon name="upload" />
          Publish
        </Button>
      )}
      <Button type="button" disabled={disabled} title={title} onClick={onRun}>
        <Icon name="play" />
        {waiting ? 'Queued…' : 'Run'}
      </Button>
    </>
  )
}

/** Shared status banners, run error, orchestrator warning, and publish dialog for a target detail route. */
export function TargetRunBanners({
  project,
  owner,
  noun,
  label,
  created,
  saved,
  onDismissDone,
  startedRun,
  onDismissStartedRun,
  code,
  canManage,
  versions,
  error,
  needsOrchestrator,
  publishing,
  onPublishingChange,
}: {
  project: string
  owner: VersionOwner
  noun: 'ingestion' | 'transformation'
  label: string
  /** It was just created, or its edit page just saved it. */
  created?: boolean
  saved?: boolean
  onDismissDone: () => void
  startedRun: Run | null
  onDismissStartedRun: () => void
  code: PublishedCodeState
  canManage: boolean
  versions: ReactNode
  error: Error | null
  needsOrchestrator: boolean
  publishing: boolean
  onPublishingChange: (open: boolean) => void
}) {
  return (
    <>
      {created && (
        <Banner tone="ok" role="status" className="mb-0" onDismiss={onDismissDone}>
          Created {noun} <strong>{label}</strong>. Run it now, or add it to a job.
        </Banner>
      )}
      {saved && (
        <Banner tone="ok" role="status" className="mb-0" onDismiss={onDismissDone}>
          Settings saved.{code.status !== 'not-published' && ' Runs run a new main file once the folder is published.'}
        </Banner>
      )}
      {startedRun && (
        <Banner tone="ok" role="status" className="mb-0" onDismiss={onDismissStartedRun}>
          Started run{' '}
          <Link to="/p/$project/runs/$run" params={{ project, run: startedRun.id }}>
            {runName(startedRun)}
          </Link>
          .
        </Banner>
      )}
      {code.status === 'unpublished' && (
        <Banner tone="info" className="mb-0">
          Runs run the version an owner published last, and none is published yet.{' '}
          {canManage ? 'Publish the folder to run it.' : 'Ask a project owner to publish the folder.'}
        </Banner>
      )}
      {code.status === 'installing' && (
        <Banner tone="info" role="status" className="mb-0">
          Installing the packages of version {code.current}: it runs once they are.
        </Banner>
      )}
      {code.status === 'failed' && (
        <Banner tone="fail" role="status" className="mb-0">
          The packages of version {code.current} could not be installed, so it cannot run. Its build
          log in {versions} says why.{' '}
          {canManage
            ? 'Publish again to install them again.'
            : 'Ask a project owner to publish again.'}
        </Banner>
      )}
      <ErrorMessage error={error} />
      <NoOrchestrator when={needsOrchestrator} />
      <PublishDialog
        owner={owner}
        label={label}
        open={publishing}
        onOpenChange={onPublishingChange}
      />
    </>
  )
}
