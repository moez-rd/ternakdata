import { useEffect, useState } from 'react'
import type { BackupItem, Backups } from '@/api/client'
import { StatusBadge } from '@/components/StatusBadge'
import { EmptyState } from '@/components/ui/EmptyState'
import {
  Table,
  TableBody,
  TableCell,
  TableColumnHeader,
  TableHead,
  TableRow,
  TableRowHeader,
} from '@/components/ui/Table'
import { When } from '@/features/backups/When'
import { formatBytes, formatDateTime, formatDuration } from '@/lib/format'

/** The latest backups and checks, with how each went. */
export function BackupHistory({ backups }: { backups: Backups }) {
  return (
    <section aria-labelledby="history" className="mt-4 flex flex-col gap-3">
      <h2 id="history" className="m-0">
        History
      </h2>
      {backups.items.length === 0 ? (
        <EmptyState title="No backups yet">
          {backups.next_at && (
            <>
              The first one is made at <When at={backups.next_at} />, or when you click Back up now.{' '}
            </>
          )}
          It copies everything, so it may take hours. Later ones copy only what is new.
        </EmptyState>
      ) : (
        <>
          <Table className="max-md:table-fixed md:min-w-[44rem]">
            <TableHead>
              <TableRow>
                <TableColumnHeader className="max-md:w-[54%] max-md:pr-2 max-md:pl-0">
                  Started
                </TableColumnHeader>
                <TableColumnHeader className="max-md:hidden">What</TableColumnHeader>
                <TableColumnHeader className="max-md:px-0 md:w-[36%]">Status</TableColumnHeader>
                <TableColumnHeader className="max-md:hidden">Duration</TableColumnHeader>
                <TableColumnHeader className="max-md:hidden">Size</TableColumnHeader>
                <TableColumnHeader className="max-md:hidden">Asked by</TableColumnHeader>
              </TableRow>
            </TableHead>
            <TableBody>
              {backups.items.map((item) => (
                <ItemRow key={item.id} item={item} />
              ))}
            </TableBody>
          </Table>
          <p className="m-0 text-sm text-muted">
            The latest 100. A restore can use each backup that was not removed.
          </p>
        </>
      )}
    </section>
  )
}

const NONE = <span className="text-muted">-</span>
const CELL = 'align-top whitespace-nowrap max-md:hidden'

function ItemRow({ item }: { item: BackupItem }) {
  const what = item.kind === 'backup' ? 'Backup' : item.reads === 'all' ? 'Check of all data' : 'Check'
  const size = item.size === null ? null : formatBytes(item.size)
  const asker = askerOf(item)
  const took = hasDuration(item) && <Duration item={item} />
  const other = item.other_installation && 'Of another installation'
  return (
    <TableRow>
      <TableRowHeader className="align-top max-md:pr-2 max-md:pl-0">
        <span className="whitespace-nowrap tabular-nums">
          {formatDateTime(item.started_at ?? item.created_at)}
        </span>
        {/* A phone has two columns: the others are lines under the time. */}
        <span className="flex flex-col text-sm font-normal text-muted md:hidden">
          <span>{what}</span>
          {other && <span>{other}</span>}
          {(took || size) && (
            <span>
              {took}
              {took && size && ', '}
              {size}
            </span>
          )}
          {asker && <span>{asker}</span>}
          {item.removed && <span>Removed since</span>}
        </span>
      </TableRowHeader>
      <TableCell className={CELL}>
        {what}
        {other && <span className="block text-sm text-muted">{other}</span>}
      </TableCell>
      <TableCell className="align-top max-md:px-0">
        <ItemStatus item={item} />
      </TableCell>
      <TableCell className={CELL}>{took || NONE}</TableCell>
      <TableCell className={CELL}>
        {size ?? NONE}
        {item.removed && <span className="block text-sm text-muted">Removed since</span>}
      </TableCell>
      <TableCell className={CELL}>{asker ?? NONE}</TableCell>
    </TableRow>
  )
}

function askerOf({ cause, asked_by }: BackupItem): string | null {
  switch (cause) {
    case 'person':
      // Nobody is known without a login, or once the user is deleted.
      return asked_by?.display_name ?? asked_by?.email ?? 'Console or API'
    case 'schedule':
      return 'Schedule'
    case 'command':
      return 'Command line'
    default:
      return null
  }
}

/** Of a backup that was only found at the destination, one moment is known. */
const hasDuration = (item: BackupItem) =>
  item.started_at !== null &&
  item.cause !== null &&
  (item.finished_at !== null || item.status === 'running')

function Duration({ item }: { item: BackupItem }) {
  const [now, setNow] = useState(() => new Date().toISOString())
  const { started_at, finished_at } = item
  useEffect(() => {
    if (finished_at !== null) return
    const timer = setInterval(() => setNow(new Date().toISOString()), 1000)
    return () => clearInterval(timer)
  }, [finished_at])
  return started_at && formatDuration(started_at, finished_at ?? now)
}

function ItemStatus({ item }: { item: BackupItem }) {
  return (
    <div className="flex flex-col items-start gap-1 text-sm whitespace-pre-line wrap-anywhere">
      <StatusBadge status={item.status} />
      {item.step && <span className="text-muted">{item.step}</span>}
      {item.error && <span className="text-danger">{item.error}</span>}
      {item.warning && <span className="text-danger">{item.warning}</span>}
      {item.tries > 1 && item.last_try_at && (
        <span className="text-muted">
          {item.tries} tries, the last at <When at={item.last_try_at} />
        </span>
      )}
    </div>
  )
}
