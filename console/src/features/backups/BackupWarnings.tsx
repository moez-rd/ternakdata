import { Link } from '@tanstack/react-router'
import type { ReactNode } from 'react'
import type { Backups } from '@/api/client'
import { Banner } from '@/components/ui/Banner'
import { useBackupWarnings } from '@/features/backups/api'
import { BackupDocs } from '@/features/backups/BackupDocs'
import { newestGood, warningTone, type BackupWarning } from '@/features/backups/backups'
import { dismissOff } from '@/features/backups/dismissedOff'
import { When } from '@/features/backups/When'

const TITLES: Record<BackupWarning, string> = {
  not_running: 'The backup service is not running',
  late: 'Backups are late',
  settings: 'Backups cannot be made',
  failed: 'The last backup failed',
  damage: 'A check found damage in the backups',
  off: 'Backups are off',
}

function WarningBanner({
  warning,
  onDismiss,
  children,
}: {
  warning: BackupWarning
  onDismiss?: () => void
  children: ReactNode
}) {
  return (
    <Banner
      tone={warningTone(warning)}
      role="status"
      // The accent color of links is too weak on these tints.
      className="mb-0 [&_a]:text-text"
      title={TITLES[warning]}
      onDismiss={onDismiss}
    >
      {children}
    </Banner>
  )
}

function Newest({ backups }: { backups: Backups }) {
  const good = newestGood(backups)
  return good ? (
    <>
      The newest good one is from <When at={good.started_at ?? good.created_at} />.
    </>
  ) : (
    <>There is no good one yet.</>
  )
}

function Since({ backups }: { backups: Backups }) {
  const good = newestGood(backups)
  return good ? (
    <>
      None has succeeded since <When at={good.started_at ?? good.created_at} />.
    </>
  ) : (
    <>None has succeeded yet.</>
  )
}

/** For platform admins, on the pages they land on: Projects and a project's overview. */
export function BackupWarnings() {
  const { backups, warnings } = useBackupWarnings()
  if (!backups || warnings.length === 0) return null
  const body: Record<BackupWarning, ReactNode> = {
    not_running: <>No backup is made until it runs again.</>,
    late: <Since backups={backups} />,
    settings: (
      <>
        A setting in <code>.env</code> is wrong.
      </>
    ),
    failed: <Newest backups={backups} />,
    damage: <>Some of them may not restore.</>,
    off: <>If this server is lost, everything on it is lost.</>,
  }
  const { off_since } = backups
  return (
    <div className="flex flex-col gap-2">
      {warnings.map((warning) => (
        <WarningBanner
          key={warning}
          warning={warning}
          onDismiss={warning === 'off' && off_since ? () => dismissOff(off_since) : undefined}
        >
          <p className="m-0">
            {body[warning]}{' '}
            <Link to="/backups">{warning === 'off' ? 'Set up backups' : 'Go to Backups'}</Link>
          </p>
        </WarningBanner>
      ))}
    </div>
  )
}

/** The same on the Backups page, with the cause and what to do. That backups are off is the page's
 * content instead. */
export function BackupProblems({
  backups,
  warnings,
}: {
  backups: Backups
  warnings: Exclude<BackupWarning, 'off'>[]
}) {
  const reason = backups.reason && (
    <p className="mb-1 whitespace-pre-line wrap-anywhere">{backups.reason}</p>
  )
  const body: Record<Exclude<BackupWarning, 'off'>, ReactNode> = {
    not_running: (
      <p className="m-0">
        {backups.service_seen_at ? (
          <>
            It was last seen <When at={backups.service_seen_at} />. No backup is made until it runs
            again.
          </>
        ) : (
          'It has not started yet. No backup is made until it runs.'
        )}{' '}
        On the server, <code>docker compose up -d</code> starts it, and{' '}
        <code>docker compose logs backup</code> says why it{' '}
        {backups.service_seen_at ? 'stopped' : 'did not start'}.
      </p>
    ),
    late: (
      <>
        {reason}
        <p className="m-0">
          <Since backups={backups} /> Old backups stay until a new one succeeds.
        </p>
      </>
    ),
    settings: (
      <>
        {reason}
        <p className="m-0">
          No backup is made until it is right. Change <code>.env</code> on the server, then run{' '}
          <code>docker compose up -d</code>.
        </p>
      </>
    ),
    failed: (
      <>
        {reason}
        <p className="m-0">
          <Newest backups={backups} /> Old backups stay until a new one succeeds.
        </p>
      </>
    ),
    damage: (
      <>
        <p className="mb-1 wrap-anywhere">Found first: {backups.damage?.found}</p>
        <p className="m-0">
          Some backups may not restore. No old one is removed until a check of all data finds no
          damage. <BackupDocs to="#damage">What to do</BackupDocs>
        </p>
      </>
    ),
  }
  return (
    <div className="flex flex-col gap-2">
      {warnings.map((warning) => (
        <WarningBanner key={warning} warning={warning}>
          {body[warning]}
        </WarningBanner>
      ))}
    </div>
  )
}
