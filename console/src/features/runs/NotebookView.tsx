import { Markdown } from '@/components/Markdown'
import {
  type ExecutedNotebook,
  isInjectedParameters,
  type NotebookCell,
  type NotebookOutput,
  outputView,
  text,
} from '@/features/runs/notebook'
import { OutputFrame } from '@/features/runs/OutputFrame'
import { cn } from '@/lib/cn'

/** An executed notebook, read-only: each cell's source, then what it showed. */
export function NotebookView({ notebook }: { notebook: ExecutedNotebook }) {
  return (
    <ol className="m-0 list-none space-y-3 p-0">
      {notebook.cells.map((cell, index) => (
        <li key={cell.id ?? index}>
          <Cell cell={cell} />
        </li>
      ))}
    </ol>
  )
}

function Cell({ cell }: { cell: NotebookCell }) {
  const source = text(cell.source)
  if (cell.cell_type === 'markdown') {
    return source.trim() ? (
      <div className="pl-14 max-md:pl-0">
        <Markdown>{source}</Markdown>
      </div>
    ) : null
  }
  if (cell.cell_type !== 'code') {
    return <Pre className="ml-14 max-md:ml-0">{source}</Pre>
  }
  const count = cell.execution_count ? `[${cell.execution_count}]` : '[ ]'
  const label = isInjectedParameters(cell)
    ? 'Parameters of this run'
    : cell.metadata?.language === 'sql'
      ? 'SQL'
      : null
  return (
    <div className="flex gap-2">
      <span
        className="w-12 shrink-0 pt-2 text-right font-mono text-xs text-muted tabular-nums max-md:hidden"
        aria-label={cell.execution_count ? `Cell ${count}` : 'Cell not run'}
      >
        {count}
      </span>
      <div className="min-w-0 flex-1 overflow-hidden rounded-md border border-border">
        {label && (
          <div className="border-b border-border bg-surface px-3 py-1 text-xs text-muted">{label}</div>
        )}
        <Pre className="border-0 rounded-none">{source}</Pre>
        {(cell.outputs ?? []).length > 0 && (
          <div className="space-y-1 border-t border-border bg-code-bg px-3 py-2">
            {(cell.outputs ?? []).map((output, index) => (
              <Output key={index} output={output} title={`Output ${index + 1} of cell ${count}`} />
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

function Output({ output, title }: { output: NotebookOutput; title: string }) {
  const view = outputView(output)
  switch (view?.kind) {
    case 'text':
      return (
        <pre
          className={cn(
            'm-0 font-mono text-xs leading-relaxed whitespace-pre-wrap wrap-anywhere',
            view.error && 'rounded-sm bg-fail-bg px-2 py-1 text-fail',
          )}
        >
          {view.text}
        </pre>
      )
    case 'markdown':
      return <Markdown>{view.text}</Markdown>
    case 'image':
      return <img src={view.src} alt={title} className="max-w-full" />
    case 'frame':
      return <OutputFrame html={view.html} title={title} />
    default:
      return (
        <p className="m-0 text-xs italic text-muted">
          An output of a kind the console does not show ({Object.keys(output.data ?? {}).join(', ') || output.output_type})
        </p>
      )
  }
}

function Pre({ children, className }: { children: string; className?: string }) {
  return (
    <pre
      className={cn(
        'm-0 overflow-x-auto rounded-md border border-border bg-code-bg px-3 py-2 font-mono text-sm leading-relaxed',
        className,
      )}
    >
      {children || ' '}
    </pre>
  )
}
