import { useSuspenseQuery } from '@tanstack/react-query'
import { createFileRoute, Link } from '@tanstack/react-router'
import { useState } from 'react'
import type { Backups } from '@/api/client'
import { meQuery } from '@/api/me'
import { StatusBadge } from '@/components/StatusBadge'
import { DetailPage } from '@/components/templates/DetailPage'
import { FormSection } from '@/components/templates/FormPage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import { Badge, type BadgeTone } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { Properties, Property } from '@/components/ui/Properties'
import { backupsQuery, useAskForBackup } from '@/features/backups/api'
import { BackupDocs } from '@/features/backups/BackupDocs'
import { BackupHistory } from '@/features/backups/BackupHistory'
import {
  blockedBy,
  canBeChecked,
  keptCount,
  newestGood,
  retriesSchedule,
  warningsOf,
} from '@/features/backups/backups'
import { BackupProblems } from '@/features/backups/BackupWarnings'
import { CheckBackupsDialog } from '@/features/backups/CheckBackupsDialog'
import { SetUpBackups } from '@/features/backups/SetUpBackups'
import { When } from '@/features/backups/When'
import { formatDateTime, formatDuration } from '@/lib/format'
import { buttonStyles } from '@/lib/styles'
import { toast } from '@/lib/toast'

export const Route = createFileRoute('/backups')({
  staticData: { template: true },
  loader: async ({ context }) => {
    const me = await context.queryClient.ensureQueryData(meQuery())
    if (me.is_platform_admin) {
      await context.queryClient.ensureQueryData(backupsQuery())
    }
  },
  component: BackupsPage,
})

function BackupsPage() {
  const { data: me } = useSuspenseQuery(meQuery())
  if (!me.is_platform_admin) {
    return (
      <div className="flex flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
        <TemplateHeader breadcrumb={[{ label: 'Backups' }]} title="Backups" />
        <EmptyState
          title="Platform admins only"
          action={
            <Link to="/projects" className={buttonStyles('quiet')}>
              Back to projects
            </Link>
          }
        >
          Only platform admins see backups.
        </EmptyState>
      </div>
    )
  }
  return <BackupsOverview />
}

function BackupsOverview() {
  const { data: backups } = useSuspenseQuery(backupsQuery())
  const [checking, setChecking] = useState(false)
  const start = useAskForBackup()
  const off = backups.off_since !== null
  const blocked = blockedBy(backups) !== null || start.isPending
  const problems = warningsOf(backups, null).filter((warning) => warning !== 'off')

  function backUp() {
    start.mutate(undefined, {
      onSuccess: () =>
        toast.add({ type: 'info', title: 'Backup asked for. It starts in a few seconds.' }),
      onError: (error) =>
        toast.add({
          type: 'error',
          title: 'The backup was not asked for',
          description: error.message,
        }),
    })
  }

  return (
    <>
      <DetailPage
        breadcrumb={[{ label: 'Backups' }]}
        title="Backups"
        kind="Backups"
        badge={<StateBadges backups={backups} />}
        action={
          !off && (
            <>
              {canBeChecked(backups) && (
                <Button
                  type="button"
                  variant="quiet"
                  disabled={blocked}
                  onClick={() => setChecking(true)}
                >
                  Check backups
                </Button>
              )}
              <Button type="button" disabled={blocked} onClick={backUp}>
                Back up now
              </Button>
            </>
          )
        }
        banner={
          problems.length > 0 && <BackupProblems backups={backups} warnings={problems} />
        }
      >
        {off ? <SetUpBackups /> : <Summary backups={backups} />}
        {(!off || backups.items.length > 0) && <BackupHistory backups={backups} />}
      </DetailPage>
      <CheckBackupsDialog open={checking} onOpenChange={setChecking} backups={backups} />
    </>
  )
}

const STATES: Record<
  Exclude<Backups['state'], 'running' | 'failed'>,
  { tone: BadgeTone; label: string }
> = {
  off: { tone: 'neutral', label: 'off' },
  waiting: { tone: 'neutral', label: 'waiting for the first' },
  fine: { tone: 'ok', label: 'up to date' },
  late: { tone: 'fail', label: 'late' },
  not_running: { tone: 'warn', label: 'not running' },
}

function StateBadges({ backups: { state, damage } }: { backups: Backups }) {
  return (
    <span role="status" className="inline-flex flex-wrap gap-1.5">
      {state === 'running' || state === 'failed' ? (
        <StatusBadge status={state} />
      ) : (
        <Badge tone={STATES[state].tone}>{STATES[state].label}</Badge>
      )}
      {damage && <Badge tone="fail">damaged</Badge>}
    </span>
  )
}

function Summary({ backups }: { backups: Backups }) {
  const { destination, last_check: check, problem, schedule, keep_daily, keep_weekly } = backups
  const good = newestGood(backups)
  const kept = keptCount(backups)
  return (
    <FormSection title="Summary">
      <Properties columns={3}>
        <Property
          label="Newest good backup"
          // One that was only found at the destination has no cause, and no known duration.
          note={
            good?.cause && good.started_at && good.finished_at &&
            `Took ${formatDuration(good.started_at, good.finished_at)}`
          }
        >
          {good ? formatDateTime(good.started_at ?? good.created_at) : 'None yet'}
        </Property>
        <Property
          label="Next backup"
          note={
            schedule &&
            (retriesSchedule(backups)
              ? 'Tried every hour until one succeeds'
              : `${schedule} in ${backups.timezone}`)
          }
        >
          {backups.next_at ? (
            formatDateTime(backups.next_at)
          ) : problem === 'not_running' ? (
            'Once the service runs'
          ) : (
            <>
              When <code>.env</code> is right
            </>
          )}
        </Property>
        <Property
          label="Last check"
          note={
            check && (
              <>
                <When at={check.finished_at} />
                {check.reads === 'part' && (
                  <>
                    ,{' '}
                    <span className="whitespace-nowrap">
                      read part {check.part} of {check.parts}
                    </span>
                  </>
                )}
                {check.reads === 'all' && ', read all data'}
              </>
            )
          }
        >
          {backups.damage ? (
            <span className="text-fail">Damage found</span>
          ) : check ? (
            'No damage found'
          ) : (
            'None yet'
          )}
        </Property>
        <Property
          label="Kept"
          note={keep_daily !== null && `Of the last ${keep_daily} days and ${keep_weekly} weeks`}
        >
          {kept === 1 ? '1 backup' : `${kept} backups`}
        </Property>
        <Property
          label="Destination"
          note={destination?.kind === 's3' && destination.endpoint.replace(/^https?:\/\//, '')}
        >
          {destinationText(destination)}
        </Property>
      </Properties>
      <p className="border-t border-border pt-4 text-sm text-muted">
        The destination, the schedule and how many are kept are set in <code>.env</code> on the
        server, not here. A restore is a script. <BackupDocs>How backups work</BackupDocs>
      </p>
    </FormSection>
  )
}

function destinationText(destination: Backups['destination']) {
  if (!destination) return '-'
  if (destination.kind === 'folder') return destination.path
  return [destination.bucket, destination.folder].filter(Boolean).join('/')
}
