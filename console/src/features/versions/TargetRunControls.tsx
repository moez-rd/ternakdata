import { Link } from '@tanstack/react-router'
import type { ReactNode } from 'react'
import type { MissingGrant, Run, RunAs } from '@/api/client'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { MissingGrants } from '@/features/grants/MissingGrants'
import { NoOrchestrator } from '@/features/runs/NoOrchestrator'
import { runName } from '@/features/runs/runs'
import { PublishDialog } from '@/features/versions/PublishDialog'
import type {
  PublishedCodeState,
  VersionOwner,
} from '@/features/versions/publishedTarget'

/** Header Publish and Run controls for a target detail route. */
export function TargetRunActions({
  canPublish,
  waiting,
  disabled,
  title,
  onPublish,
  onRun,
}: {
  /** It has workspace code, and the caller may publish it. */
  canPublish: boolean
  waiting: boolean
  disabled: boolean
  title?: string
  onPublish: () => void
  onRun: () => void
}) {
  return (
    <>
      {canPublish && (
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
  runAs,
  missingGrants = [],
  created,
  saved,
  onDismissDone,
  startedRun,
  onDismissStartedRun,
  code,
  refusal,
  canPublish,
  publisher,
  versions,
  error,
  needsOrchestrator,
  publishing,
  onPublishingChange,
}: {
  project: string
  owner: VersionOwner
  noun: 'ingestion' | 'transformation' | 'job'
  label: string
  /** The account it runs as, and the grants this account lacks. A job has none to check. */
  runAs?: RunAs
  missingGrants?: readonly MissingGrant[]
  /** It was just created, or its edit page just saved it. */
  created?: boolean
  saved?: boolean
  onDismissDone: () => void
  startedRun: Run | null
  onDismissStartedRun: () => void
  code: PublishedCodeState
  /** Why the caller may not run it, whatever its code. */
  refusal?: string
  canPublish: boolean
  /** Who to ask to publish it, when the caller may not. */
  publisher: string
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
          Created {noun} <strong>{label}</strong>
          {noun !== 'job'
            ? '. Run it now, or add it to a job.'
            : code.status === 'not-published'
              ? '.'
              : ' and published version 1.'}
        </Banner>
      )}
      {saved && (
        <Banner tone="ok" role="status" className="mb-0" onDismiss={onDismissDone}>
          Settings saved.
          {/* A job's page says what changed since its version. */}
          {noun !== 'job' &&
            code.status !== 'not-published' &&
            ' Runs run a new main file once the folder is published.'}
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
      {runAs && (
        <MissingGrants project={project} account={runAs} missing={missingGrants} fails="Runs" />
      )}
      {code.status === 'unpublished' && (
        <Banner tone="info" className="mb-0">
          Runs run the version published last, and none is published yet.{' '}
          {canPublish ? 'Publish the folder to run it.' : `Ask ${publisher} to publish the folder.`}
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
          {canPublish
            ? 'Publish again to install them again.'
            : `Ask ${publisher} to publish again.`}
        </Banner>
      )}
      {refusal && (
        <Banner tone="info" className="mb-0">
          {refusal}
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
