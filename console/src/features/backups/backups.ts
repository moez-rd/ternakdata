import type { BackupItem, Backups, CheckReads } from '@/api/client'

const isBackup = (item: BackupItem) => item.kind === 'backup' && item.status === 'succeeded' && !item.removed

/** Good backups of this installation that are still at the destination, the newest first. Those of
 * the server that it was restored from say nothing about how its own go. */
const ownBackups = (backups: Backups) =>
  backups.items.filter((item) => isBackup(item) && !item.other_installation)

export const newestGood = (backups: Backups): BackupItem | undefined => ownBackups(backups)[0]

export const keptCount = (backups: Backups) => ownBackups(backups).length

/** Whether there is anything to check, which may be another installation's. */
export const canBeChecked = (backups: Backups) => backups.items.some(isBackup)

/** Whether a backup of the schedule failed and none has succeeded since: it is tried every hour. One
 * that a person asked for is not tried again. */
export function retriesSchedule(backups: Backups): boolean {
  const last = backups.items.find(
    (item) =>
      item.kind === 'backup' &&
      !item.other_installation &&
      (item.status === 'succeeded' || (item.status === 'failed' && item.cause === 'schedule')),
  )
  return last?.status === 'failed'
}

/** The one that waits to start or runs. */
export const activeItem = (backups: Backups) =>
  backups.items.find((item) => item.status === 'queued' || item.status === 'running')

/** `settings`: .env is wrong, so that no backup can be made. */
export type BackupWarning = 'not_running' | 'late' | 'settings' | 'failed' | 'damage' | 'off'

/** The service tells no schedule while .env is wrong. */
const settingsAreWrong = ({ problem, schedule }: Backups) =>
  (problem === 'failed' || problem === 'late') && schedule === null

/** What to warn about, the worst first. `dismissed`: the `off_since` whose warning was dismissed. */
export function warningsOf(backups: Backups, dismissed: string | null): BackupWarning[] {
  const { problem, damage, off_since } = backups
  const warnings: BackupWarning[] = []
  if (problem) {
    warnings.push(problem === 'failed' && settingsAreWrong(backups) ? 'settings' : problem)
  } else if (off_since !== null && off_since !== dismissed) {
    warnings.push('off')
  }
  if (damage) {
    warnings.push('damage')
  }
  return warnings
}

export type WarningTone = 'warn' | 'fail'

export const warningTone = (warning: BackupWarning): WarningTone =>
  warning === 'off' || warning === 'not_running' ? 'warn' : 'fail'

/** The worst tone of several, for the marks in the sidebar. */
export function worstTone(warnings: BackupWarning[]): WarningTone | null {
  const tones = warnings.map(warningTone)
  return tones.includes('fail') ? 'fail' : (tones[0] ?? null)
}

/** Why no backup or check can be started now, as the API would refuse it. Null: one can. */
export function blockedBy(backups: Backups): 'not_running' | 'off' | 'settings' | 'active' | null {
  if (backups.problem === 'not_running') return 'not_running'
  if (backups.off_since !== null) return 'off'
  if (settingsAreWrong(backups)) return 'settings'
  return activeItem(backups) ? 'active' : null
}

/** What a check reads unless the person chooses otherwise. Only one of all data clears damage. */
export const defaultReads = (backups: Backups): CheckReads => (backups.damage ? 'all' : 'structure')

/** In ms. The service's state follows the end of a backup by some seconds. */
const SETTLES = 15_000

/** How long until the next look, in ms: short while something waits, runs or has just ended. */
export function pollInterval(backups: Backups | undefined): number {
  if (!backups) return 30_000
  if (activeItem(backups)) return 2000
  const seen = backups.problem === 'not_running' ? null : backups.service_seen_at
  const settling = backups.items.some(
    (item) => seen && item.finished_at && Date.parse(seen) - Date.parse(item.finished_at) < SETTLES,
  )
  return settling ? 2000 : 30_000
}
