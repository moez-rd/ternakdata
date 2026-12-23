import { Popover } from '@base-ui/react/popover'
import { memo, useId, useMemo, useState, type CSSProperties, type ReactNode } from 'react'
import { Icon } from '@/components/Icon'
import { cn } from '@/lib/cn'
import {
  columnKind,
  columnStats,
  formatCount,
  formatMean,
  formatShare,
  type ColumnKind,
  type ColumnStats,
  type ValueCount,
} from '@/lib/columnStats'
import { loadStatisticsFolded, saveStatisticsFolded } from '@/lib/gridStatistics'

export interface DataColumn {
  name: string
  /** The Spark SQL type, such as `bigint` or `decimal(12,2)`. */
  type: string
}

/**
 * Rows of data, such as query results or a table's sample: a line around every cell, row
 * numbers, and each column's type under its name. Lists of things use `Table` instead.
 *
 * Under the column names, the statistics of the rows shown sum up each column; one click folds
 * them in every grid. The grid is its own scroll box: the column names stay in view, the
 * statistics scroll away with the rows. Give it a height with `className`.
 */
export function DataGrid({
  columns,
  rows,
  label,
  initiallyFolded,
  className,
}: {
  columns: DataColumn[]
  rows: unknown[][]
  /** Names the scroll box for screen readers, such as "Query results". */
  label: string
  /** Folds the statistics at first whatever this browser chose last, as for a story. */
  initiallyFolded?: boolean
  className?: string
}) {
  const kinds = useMemo(() => columns.map((column) => columnKind(column.type)), [columns])
  const stats = useMemo(
    () => columns.map((column, index) => columnStats(column.type, rows.map((row) => row[index]))),
    [columns, rows],
  )
  const [folded, setFolded] = useState(() => initiallyFolded ?? loadStatisticsFolded())
  const statsId = useId()

  function toggle() {
    setFolded(!folded)
    saveStatisticsFolded(!folded)
  }

  return (
    <div
      role="region"
      aria-label={label}
      // A scroll box needs to take the focus, so the keyboard can scroll it.
      tabIndex={0}
      className={cn(
        // Relative, so that the screen reader labels inside stay in the scroll box.
        'relative overflow-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent',
        className,
      )}
    >
      <table className="m-0 w-auto border-separate border-spacing-0 rounded-none border-0 bg-transparent text-code">
        <thead>
          <tr>
            <th scope="col" className={cn(headerStyles, 'text-right align-middle')}>
              #
            </th>
            {columns.map((column, index) => (
              <th key={index} scope="col" className={cn(headerStyles, kinds[index] === 'number' && 'text-right')}>
                <span className="block font-semibold text-text">{column.name}</span>
                <span className="block text-sm font-normal text-muted">{column.type}</span>
              </th>
            ))}
          </tr>
          {rows.length > 0 && (
            <>
              <tr>
                <td colSpan={columns.length + 1} className={cn(lineStyles, 'bg-bg p-0')}>
                  <button
                    type="button"
                    aria-expanded={!folded}
                    aria-controls={statsId}
                    onClick={toggle}
                    className="sticky left-0 inline-flex min-h-8 items-center gap-2 px-3 py-1 font-medium text-text hover:text-accent focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent pointer-coarse:min-h-11"
                  >
                    <Icon
                      name="chevron-right"
                      size={14}
                      className={cn('transition-transform motion-reduce:transition-none', !folded && 'rotate-90')}
                    />
                    Statistics
                    <span className="text-sm font-normal text-muted">
                      of the {formatCount(rows.length)} {rows.length === 1 ? 'row' : 'rows'} shown
                    </span>
                  </button>
                </td>
              </tr>
              <tr id={statsId} hidden={folded}>
                <td className={cn(lineStyles, 'bg-bg')} />
                {columns.map((column, index) => (
                  <td key={index} className={cn(lineStyles, 'h-px bg-bg p-0 align-top')}>
                    <ColumnStatistics column={column} stats={stats[index]!} />
                  </td>
                ))}
              </tr>
            </>
          )}
        </thead>
        <tbody>
          {rows.length > 0 ? (
            <Rows rows={rows} kinds={kinds} />
          ) : (
            <tr>
              <td colSpan={columns.length + 1} className={cn(cellStyles, 'bg-bg text-muted')}>
                No rows.
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  )
}

const lineStyles = 'border-r border-b border-grid'
const headerStyles = cn(
  lineStyles,
  'sticky top-0 z-10 bg-bg px-3 py-1.5 text-left align-top font-normal whitespace-nowrap',
)
const cellStyles = cn(lineStyles, 'px-3 py-1.5 align-top whitespace-nowrap tabular-nums')

/** The rows, kept apart so that folding the statistics does not draw them again. */
const Rows = memo(function Rows({ rows, kinds }: { rows: unknown[][]; kinds: ColumnKind[] }) {
  return rows.map((row, rowIndex) => (
    <tr key={rowIndex} className="group">
      <td className={cn(cellStyles, 'w-px bg-bg text-right text-muted group-hover:bg-hover')}>{rowIndex + 1}</td>
      {row.map((value, index) => (
        <td
          key={index}
          className={cn(cellStyles, 'bg-bg group-hover:bg-hover', kinds[index] === 'number' && 'text-right')}
        >
          <Cell value={value} />
        </td>
      ))}
    </tr>
  ))
})

/** Long text is cut; its full value shows on hover, and copies whole. */
function Cell({ value }: { value: unknown }) {
  if (value === null || value === undefined) {
    return <span className="text-muted italic">NULL</span>
  }
  const text = typeof value === 'object' ? JSON.stringify(value) : String(value)
  return (
    <div className="max-w-[22rem] truncate" title={text.length > 40 ? text : undefined}>
      {text}
    </div>
  )
}

/** A column's statistics in short; a click opens its exact numbers. */
function ColumnStatistics({ column, stats }: { column: DataColumn; stats: ColumnStats }) {
  return (
    <Popover.Root>
      <Popover.Trigger
        render={
          <button
            type="button"
            className="flex h-full w-full min-w-[8.5rem] flex-col px-3 py-2 text-left text-sm tabular-nums hover:bg-hover focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
          />
        }
      >
        <span className="sr-only">Statistics of {column.name}: </span>
        <Summary stats={stats} />
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Positioner side="bottom" align="start" sideOffset={4} collisionPadding={8} className="z-50">
          <Popover.Popup className="w-64 max-w-[calc(100vw-1rem)] rounded-md border border-grid bg-surface px-4 py-3 text-text shadow-lg outline-none">
            <Popover.Title className="m-0 text-base font-normal">
              <span className="font-semibold">{column.name}</span>{' '}
              <span className="text-sm text-muted">{column.type}</span>
            </Popover.Title>
            <Details stats={stats} />
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  )
}

function Summary({ stats }: { stats: ColumnStats }) {
  const present = stats.rows - stats.nulls
  const parts: ReactNode[] = []

  switch (stats.kind) {
    case 'number':
      if (stats.min !== undefined && stats.max !== undefined) {
        parts.push(
          <Histogram key="histogram" bins={stats.histogram} />,
          <Ends key="ends" left={stats.min} right={stats.max} />,
          <Muted key="mean">mean {formatMean(stats.mean ?? 0)}</Muted>,
        )
      } else if (stats.notFinite > 0) {
        parts.push(<Muted key="finite">no finite numbers</Muted>)
      }
      break
    case 'string':
      if (present === 0) {
        break
      }
      if (stats.showBar) {
        const [first] = stats.top
        parts.push(
          <Bar key="bar" parts={[...stats.top.slice(0, 3).map(({ count }) => count), stats.rest]} />,
          <Ends
            key="ends"
            left={`${valueLabel(first!.value)} ${formatShare(first!.count, stats.rows)}`}
            right={`${formatCount(stats.distinct)} distinct`}
          />,
        )
      } else {
        parts.push(<span key="distinct">{formatCount(stats.distinct)} distinct</span>)
      }
      break
    case 'boolean':
      if (present > 0) {
        parts.push(
          <Bar key="bar" parts={[stats.trueCount, stats.falseCount]} />,
          <Ends
            key="ends"
            left={`true ${formatShare(stats.trueCount, stats.rows)}`}
            right={`false ${formatShare(stats.falseCount, stats.rows)}`}
          />,
        )
      }
      break
    case 'time':
      if (stats.earliest !== undefined && stats.latest !== undefined) {
        parts.push(
          <Histogram key="histogram" bins={stats.histogram} />,
          <Ends key="ends" left={stats.earliest.slice(0, 10)} right={stats.latest.slice(0, 10)} />,
        )
      }
      break
    case 'other':
      break
  }
  if (stats.nulls > 0) {
    parts.push(<Muted key="nulls">{formatShare(stats.nulls, stats.rows)} null</Muted>)
  } else if (parts.length === 0) {
    parts.push(<Muted key="nulls">no nulls</Muted>)
  }
  return parts
}

function Details({ stats }: { stats: ColumnStats }) {
  const lines: [string, string][] = []
  let top: ValueCount[] = []

  switch (stats.kind) {
    case 'number':
      if (stats.min !== undefined && stats.max !== undefined) {
        lines.push(['Min', stats.min], ['Max', stats.max], ['Mean', formatMean(stats.mean ?? 0)])
      }
      break
    case 'string':
      lines.push(['Distinct', formatCount(stats.distinct)])
      // When no value comes twice, the most common ones are only the first ones.
      top = (stats.top[0]?.count ?? 0) > 1 ? stats.top : []
      break
    case 'boolean':
      lines.push(['True', formatCount(stats.trueCount)], ['False', formatCount(stats.falseCount)])
      break
    case 'time':
      if (stats.earliest !== undefined && stats.latest !== undefined) {
        lines.push(['Earliest', stats.earliest], ['Latest', stats.latest])
      }
      break
    case 'other':
      break
  }
  lines.push(['Nulls', formatCount(stats.nulls)])
  if (stats.kind === 'number' && stats.notFinite > 0) {
    lines.push(['NaN or infinity', formatCount(stats.notFinite)])
  }

  return (
    <>
      <Lines lines={lines} />
      {top.length > 0 && (
        <>
          <p className="mt-0 mb-1 text-sm font-semibold text-muted">Most common</p>
          <Lines
            lines={top.map(({ value, count }) => [
              valueLabel(value),
              `${formatCount(count)} (${formatShare(count, stats.rows)})`,
            ])}
          />
        </>
      )}
    </>
  )
}

function Lines({ lines }: { lines: [string, string][] }) {
  return (
    <dl className="m-0 border-t border-border py-2 last:pb-0">
      {lines.map(([name, value], index) => (
        <div key={index} className="flex justify-between gap-3">
          <dt className="truncate text-muted">{name}</dt>
          <dd className="m-0 text-right break-all tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  )
}

function valueLabel(value: string): string {
  return value === '' ? '(empty)' : value
}

function Muted({ children }: { children: ReactNode }) {
  return <span className="text-muted">{children}</span>
}

function Ends({ left, right }: { left: string; right: string }) {
  return (
    <span className="flex justify-between gap-3">
      <span className="max-w-40 truncate">{left}</span>
      <span className="truncate text-muted">{right}</span>
    </span>
  )
}

function Histogram({ bins }: { bins: number[] }) {
  const most = Math.max(...bins)
  return (
    <span aria-hidden className="mb-1 flex h-8 items-end gap-0.5">
      {bins.map((count, index) => (
        <span
          key={index}
          className="flex-1 bg-accent"
          style={{ height: count === 0 ? 0 : `${Math.max(6, (count / most) * 100)}%` }}
        />
      ))}
    </span>
  )
}

/** The shades of a split bar, from the most common value; the last part is the rest. */
const BAR_SHADES = [
  'bg-accent',
  'bg-[color-mix(in_srgb,var(--accent)_60%,var(--bg))]',
  'bg-[color-mix(in_srgb,var(--accent)_35%,var(--bg))]',
]

function Bar({ parts }: { parts: number[] }) {
  return (
    <span aria-hidden className="my-2.5 flex h-3 gap-0.5">
      {parts.map((count, index) =>
        count > 0 ? (
          <span
            key={index}
            className={cn('min-w-0.5', index === parts.length - 1 ? 'bg-grid' : BAR_SHADES[index])}
            style={{ flex: count } satisfies CSSProperties}
          />
        ) : null,
      )}
    </span>
  )
}
