import { CellFrame } from '@/components/CellFrame'
import { Code } from '@/components/Code'
import { Markdown } from '@/components/Markdown'
import { CellResult } from '@/features/runs/CellResult'
import {
  cellResults,
  type ExecutedNotebook,
  isInjectedParameters,
  isSql,
  type NotebookCell,
  notRun,
  text,
} from '@/features/runs/notebook'

/** An executed notebook, read-only: each cell's code, and what it gave below it, in one border. */
export function NotebookView({ notebook }: { notebook: ExecutedNotebook }) {
  return (
    <ol className="m-0 list-none space-y-5 rounded-lg border border-border bg-code-bg py-6 pr-6 pl-2 max-md:pr-3 max-md:pl-0">
      {notebook.cells.map((cell, index) => (
        <li key={cell.id ?? index} className="empty:hidden">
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
      // In line with the text of the code cells.
      <div className="pr-3.5 pl-[3.8125rem] max-md:pl-[3.25rem]">
        <Markdown>{source}</Markdown>
      </div>
    ) : null
  }
  if (cell.cell_type !== 'code') {
    return (
      <CellFrame aria-label="Raw cell">
        <Source label="Raw text">{source}</Source>
      </CellFrame>
    )
  }
  const name = cell.execution_count ? `Cell ${cell.execution_count}` : 'Cell not run'
  const caption = notRun(cell) ? 'Not run' : isInjectedParameters(cell) ? 'Parameters of this run' : null
  const results = cellResults(cell)
  return (
    <CellFrame aria-label={name} number={cell.execution_count ? `[${cell.execution_count}]` : '[ ]'} sql={isSql(cell)}>
      {caption && <p className="m-0 pt-2.5 pr-3.5 pl-[2.125rem] text-sm text-muted">{caption}</p>}
      <Source label={`Code of ${name.toLowerCase()}`} language={isSql(cell) ? 'sql' : 'python'}>
        {source}
      </Source>
      {results.map((view, index) => (
        <div key={index} className="border-t border-border">
          <CellResult view={view} title={`${results.length > 1 ? `Result ${index + 1}` : 'Result'} of ${name.toLowerCase()}`} />
        </div>
      ))}
    </CellFrame>
  )
}

/** A cell's code with its line numbers, in the measures of the editor's cells (CodeMirror.tsx). */
function Source({ children, language, label }: { children: string; language?: string; label: string }) {
  const lines = children.split('\n').length
  return (
    <div
      role="group"
      aria-label={label}
      // A scroll box needs to take the focus, so the keyboard can scroll it.
      tabIndex={0}
      className="flex overflow-x-auto py-[0.6875rem] font-mono text-code focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
    >
      <pre
        aria-hidden
        className="m-0 w-[2.125rem] shrink-0 pr-2.5 text-right font-mono text-xs leading-5 text-muted tabular-nums select-none"
      >
        {Array.from({ length: lines }, (_, index) => index + 1).join('\n')}
      </pre>
      <pre className="m-0 pr-4 font-mono whitespace-pre">
        <Code language={language}>{children}</Code>
      </pre>
    </div>
  )
}
