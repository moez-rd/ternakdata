import { useState, type ReactNode } from 'react'
import { Code } from '@/components/Code'
import { Icon, type IconName } from '@/components/Icon'
import { Markdown } from '@/components/Markdown'
import { DataGrid } from '@/components/ui/DataGrid'
import { type OutputView, PRINTOUT_LINES, type TableOutput, type TracebackLine } from '@/features/runs/notebook'
import { OutputFrame } from '@/features/runs/OutputFrame'
import { cn } from '@/lib/cn'
import { formatCount } from '@/lib/columnStats'

/** One result of a notebook's cell, as wide as the cell. `title` names it, such as
 * "Result 1 of cell 3". */
export function CellResult({ view, title }: { view: OutputView; title: string }) {
  switch (view.kind) {
    case 'table':
      return <TableResult table={view.table} title={title} />
    case 'printout':
      return <Printout text={view.text} title={title} />
    case 'stderr':
      return (
        <div className={cn(PADDING, 'bg-warn-bg')}>
          <Note icon="warning" className="mb-1 font-medium text-warn">
            stderr
          </Note>
          <pre className={cn(TEXT, 'whitespace-pre-wrap wrap-anywhere')}>{view.text}</pre>
        </div>
      )
    case 'error':
      return <ErrorResult name={view.name} message={view.message} traceback={view.traceback} title={title} />
    case 'value':
      return (
        <pre className={cn(TEXT, PADDING, 'whitespace-pre-wrap wrap-anywhere')}>
          <Code language={view.code ? 'python' : null}>{view.text}</Code>
        </pre>
      )
    case 'markdown':
      return (
        <div className={PADDING}>
          <Markdown>{view.text}</Markdown>
        </div>
      )
    case 'image':
      return (
        <div className={PADDING}>
          {/* White in both themes: a chart has black text, and often no background. */}
          <img src={view.src} alt={title} className="max-w-full rounded-md bg-white p-2" />
        </div>
      )
    case 'frame':
      return <OutputFrame html={view.html} title={title} />
    case 'unsupported':
      return (
        <Note icon="file" className={PADDING}>
          The console cannot show this output: {view.type}
        </Note>
      )
    case 'done':
      return (
        <Note icon="check" iconClassName="text-ok" className={PADDING}>
          Done{view.seconds !== null && ` in ${view.seconds.toFixed(1)} s`}. This statement returns no rows.
        </Note>
      )
  }
}

const PADDING = 'px-3.5 py-2.5'
const TEXT = 'm-0 font-mono text-sm leading-5'
/** Of a box that scrolls sideways, which the keyboard scrolls once it has the focus. */
const SCROLL =
  'overflow-x-auto whitespace-pre focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent'

function TableResult({ table, title }: { table: TableOutput; title: string }) {
  const count = table.rows.length
  return (
    <>
      <DataGrid
        columns={table.columns}
        rows={table.rows}
        label={title}
        // The cell's border is the grid's: none of its own at the edges.
        className="max-h-[22rem] [&_table]:w-full [&_tbody>tr:last-child>td]:border-b-0 [&_tr>:last-child]:border-r-0"
      />
      {/* Without rows, the grid itself says so. */}
      {count > 0 && (
        <Note icon="table" className={cn(PADDING, 'border-t border-border')}>
          {table.truncated
            ? `The first ${formatCount(count)} ${count === 1 ? 'row' : 'rows'}; there are more.`
            : `${formatCount(count)} ${count === 1 ? 'row' : 'rows'}`}
        </Note>
      )}
    </>
  )
}

function Printout({ text, title }: { text: string; title: string }) {
  const [open, setOpen] = useState(false)
  const lines = text.split('\n')
  const folds = lines.length > PRINTOUT_LINES
  return (
    <>
      <pre role="group" aria-label={title} tabIndex={0} className={cn(TEXT, PADDING, SCROLL)}>
        {folds && !open ? lines.slice(0, PRINTOUT_LINES).join('\n') : text}
      </pre>
      {folds && (
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className={cn(FOLD_BUTTON, 'mx-3.5 mb-2.5 font-medium text-accent')}
        >
          {open ? 'Show fewer lines' : `Show all ${formatCount(lines.length)} lines`}
        </button>
      )}
    </>
  )
}

const FOLD_BUTTON =
  'inline-flex items-center gap-1 rounded-sm text-sm hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent pointer-coarse:min-h-11'

function ErrorResult({
  name,
  message,
  traceback,
  title,
}: {
  name: string
  message: string
  traceback: TracebackLine[]
  title: string
}) {
  const [open, setOpen] = useState(false)
  return (
    <div className={cn(PADDING, 'bg-fail-bg text-code text-fail')}>
      <p className="m-0 whitespace-pre-wrap wrap-anywhere">
        <strong className="font-semibold">{message ? `${name}:` : name}</strong> {message}
      </p>
      {traceback.length > 0 && (
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className={cn(FOLD_BUTTON, 'mt-1')}>
          <Icon
            name="chevron-right"
            size={14}
            className={cn('transition-transform motion-reduce:transition-none', open && 'rotate-90')}
          />
          Traceback
        </button>
      )}
      {open && (
        <pre
          role="group"
          aria-label={`Traceback of ${title.toLowerCase()}`}
          tabIndex={0}
          className={cn(TEXT, SCROLL, 'mt-1.5 pb-2.5 text-text')}
        >
          {traceback.map((line, index) => (
            <span key={index} className={line.failed ? 'font-semibold text-fail' : undefined}>
              {line.text}
              {'\n'}
            </span>
          ))}
        </pre>
      )}
    </div>
  )
}

function Note({
  icon,
  iconClassName,
  className,
  children,
}: {
  icon: IconName
  iconClassName?: string
  className?: string
  children: ReactNode
}) {
  return (
    <p className={cn('m-0 flex items-center gap-2 text-sm text-muted', className)}>
      <Icon name={icon} className={iconClassName} />
      <span className="min-w-0 wrap-anywhere">{children}</span>
    </p>
  )
}
