import { useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Icon } from '@/components/Icon'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { CodeMirror } from '@/features/workspaces/editors/CodeMirror'
import type { EditorProps } from '@/features/workspaces/editors/types'

// nbformat 4, as far as this editor touches it; every other field is kept as it is.
type CellType = 'code' | 'markdown' | 'raw'
type CellKind = 'python' | 'sql' | 'markdown' | 'raw'
type Cell = {
  id: string
  cell_type: CellType
  source: string | string[]
  metadata: Record<string, unknown>
  outputs?: unknown[]
  execution_count?: number | null
}
type Notebook = {
  cells: Cell[]
  metadata: {
    kernelspec?: { language?: string }
    language_info?: { name?: string }
  }
  nbformat: number
  nbformat_minor: number
}

const CELL_KINDS: { value: CellKind; label: string }[] = [
  { value: 'python', label: 'Python' },
  { value: 'sql', label: 'SQL' },
  { value: 'markdown', label: 'Markdown' },
  { value: 'raw', label: 'Raw' },
]

function kindOf(cell: Cell): CellKind {
  if (cell.cell_type === 'code') {
    return cell.metadata.language === 'sql' ? 'sql' : 'python'
  }
  return cell.cell_type
}

const CELL_ACTION_CLASS =
  'border-transparent text-muted hover:not-disabled:bg-hover hover:not-disabled:text-text'

function parse(content: string): Notebook | null {
  try {
    const notebook = JSON.parse(content) as Notebook
    return Array.isArray(notebook.cells) ? notebook : null
  } catch {
    return null
  }
}

// As nbformat writes it; the control plane writes it again on saving.
const serialize = (notebook: Notebook) => JSON.stringify(notebook, null, 1) + '\n'

const sourceText = (source: string | string[]) => (Array.isArray(source) ? source.join('') : source)

// A cell id as Jupyter makes one.
function newId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(4))
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
}

function newCell(kind: CellKind, source = '', metadata: Record<string, unknown> = {}): Cell {
  const nextMetadata = { ...metadata }
  if (kind === 'sql') {
    nextMetadata.language = 'sql'
  } else {
    delete nextMetadata.language
  }
  const cellType: CellType = kind === 'python' || kind === 'sql' ? 'code' : kind
  const cell: Cell = { id: newId(), cell_type: cellType, source, metadata: nextMetadata }
  return cellType === 'code' ? { ...cell, outputs: [], execution_count: null } : cell
}

function MarkdownCell({ content }: { content: string }) {
  if (!content.trim()) {
    return <p className="m-0 text-sm italic text-muted">Empty markdown — double-click to edit</p>
  }

  return (
    <div className="space-y-3 text-base leading-relaxed text-text">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          h1: ({ children }) => <h1 className="mt-4 mb-2 border-b border-border pb-1 text-2xl font-semibold first:mt-0">{children}</h1>,
          h2: ({ children }) => <h2 className="mt-4 mb-2 text-lg font-semibold first:mt-0">{children}</h2>,
          h3: ({ children }) => <h3 className="mt-3 mb-1.5 text-base font-semibold first:mt-0">{children}</h3>,
          p: ({ children }) => <p className="m-0">{children}</p>,
          ul: ({ children }) => <ul className="m-0 list-disc space-y-1 pl-6">{children}</ul>,
          ol: ({ children }) => <ol className="m-0 list-decimal space-y-1 pl-6">{children}</ol>,
          blockquote: ({ children }) => (
            <blockquote className="m-0 border-l-2 border-border pl-4 text-muted">{children}</blockquote>
          ),
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noreferrer" className="text-accent underline underline-offset-2">
              {children}
            </a>
          ),
          pre: ({ children }) => (
            <pre className="m-0 overflow-x-auto rounded-md border border-border bg-bg p-3 font-mono text-code">
              {children}
            </pre>
          ),
          code: ({ className, children }) =>
            className ? (
              <code className="font-mono text-code">{children}</code>
            ) : (
              <code className="rounded bg-bg px-1 py-0.5 font-mono text-[0.9em]">{children}</code>
            ),
          table: ({ children }) => (
            <div className="overflow-x-auto">
              <table className="m-0 w-full border-collapse text-sm">{children}</table>
            </div>
          ),
          th: ({ children }) => (
            <th className="border border-border bg-bg px-3 py-1.5 text-left font-semibold">{children}</th>
          ),
          td: ({ children }) => <td className="border border-border px-3 py-1.5">{children}</td>,
          hr: () => <hr className="border-border" />,
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  )
}

/**
 * A Jupyter notebook as cells to edit, in order. Cells are not run here, and the control
 * plane keeps no outputs.
 */
export function NotebookEditor({ initial, fileType, label, onChange, onCursorChange }: EditorProps) {
  const [notebook, setNotebook] = useState(() => parse(initial))
  const [editingId, setEditingId] = useState<string | null>(null)
  const current = useRef(notebook)

  if (!notebook) {
    return (
      <Banner tone="warn">
        This notebook cannot be read: its content is not a notebook. Save it again from
        another editor.
      </Banner>
    )
  }
  const language =
    notebook.metadata.kernelspec?.language ?? notebook.metadata.language_info?.name ?? fileType.language

  function update(change: (cells: Cell[]) => Cell[]) {
    const before = current.current
    if (!before) {
      return
    }
    const next = { ...before, cells: change(before.cells) }
    current.current = next
    setNotebook(next)
    onChange(serialize(next))
  }

  function addCell(kind: CellKind) {
    const cell = newCell(kind)
    update((cells) => [...cells, cell])
    if (kind === 'markdown') {
      setEditingId(cell.id)
    }
  }

  function deleteCell(index: number, id: string) {
    update((cells) => cells.filter((_, at) => at !== index))
    setEditingId((currentId) => (currentId === id ? null : currentId))
  }

  function move(index: number, by: number) {
    update((cells) => {
      const next = [...cells]
      const [cell] = next.splice(index, 1)
      next.splice(index + by, 0, cell)
      return next
    })
  }

  function setKind(cell: Cell, kind: CellKind) {
    const text = sourceText(cell.source)
    // A cell of the new kind with the same id and text: code cells alone have outputs.
    const changed = { ...newCell(kind, text, cell.metadata), id: cell.id }
    update((cells) => cells.map((other) => (other.id === cell.id ? changed : other)))
    if (kind === 'markdown') {
      setEditingId(text.trim() ? null : cell.id)
    } else if (editingId === cell.id) {
      setEditingId(null)
    }
  }

  return (
    <div className="flex min-h-full flex-col gap-3 bg-code-bg px-6 pt-6 pb-48 max-md:px-4 max-md:pt-4 max-md:pb-32" aria-label={label} role="group">
      {notebook.cells.length === 0 && <p className="text-center text-muted">No cells yet.</p>}
      {notebook.cells.map((cell, index) => {
        const name = `Cell ${index + 1}`
        const kind = kindOf(cell)
        const isMarkdown = kind === 'markdown'
        const isEditingMarkdown = isMarkdown && editingId === cell.id
        const content = sourceText(cell.source)

        return (
          <section
            key={cell.id}
            aria-label={name}
            className="overflow-hidden rounded-md border border-border bg-code-bg focus-within:border-accent focus-within:outline-2 focus-within:-outline-offset-1 focus-within:outline-accent"
          >
            <div className="flex flex-wrap items-center gap-1 border-b border-border bg-bg px-2.5 py-1.5 text-sm">
              <span className="font-mono text-xs text-muted">[{index + 1}]</span>
              <span className="ml-auto flex items-center gap-1">
                {isMarkdown && (
                  <Button
                    type="button"
                    variant="quiet"
                    size="sm"
                    iconOnly
                    aria-label={isEditingMarkdown ? `Preview ${name.toLowerCase()}` : `Edit ${name.toLowerCase()}`}
                    title={isEditingMarkdown ? 'Done editing' : 'Edit markdown'}
                    className={CELL_ACTION_CLASS}
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => setEditingId(isEditingMarkdown ? null : cell.id)}
                  >
                    <Icon name={isEditingMarkdown ? 'check' : 'rename'} />
                  </Button>
                )}
                <Select
                  aria-label={`${name} type`}
                  size="sm"
                  value={kind}
                  onValueChange={(nextKind) => setKind(cell, nextKind)}
                  options={CELL_KINDS}
                />
                <Button
                  type="button"
                  variant="quiet"
                  size="sm"
                  iconOnly
                  aria-label={`Move ${name.toLowerCase()} up`}
                  title="Move up"
                  className={CELL_ACTION_CLASS}
                  disabled={index === 0}
                  onClick={() => move(index, -1)}
                >
                  <Icon name="move-up" />
                </Button>
                <Button
                  type="button"
                  variant="quiet"
                  size="sm"
                  iconOnly
                  aria-label={`Move ${name.toLowerCase()} down`}
                  title="Move down"
                  className={CELL_ACTION_CLASS}
                  disabled={index === notebook.cells.length - 1}
                  onClick={() => move(index, 1)}
                >
                  <Icon name="move-down" />
                </Button>
                <Button
                  type="button"
                  variant="quiet"
                  size="sm"
                  iconOnly
                  aria-label={`Delete ${name.toLowerCase()}`}
                  title="Delete cell"
                  className={`${CELL_ACTION_CLASS} hover:not-disabled:text-danger`}
                  onClick={() => deleteCell(index, cell.id)}
                >
                  <Icon name="delete" />
                </Button>
              </span>
            </div>
            {isMarkdown && !isEditingMarkdown ? (
              <div
                onDoubleClick={() => setEditingId(cell.id)}
                className="cursor-text bg-code-bg px-4 py-3"
              >
                <MarkdownCell content={content} />
              </div>
            ) : (
              <CodeMirror
                // A new kind is a new editor: the highlighting is set when it is made.
                key={kind}
                initial={content}
                language={kind === 'sql' ? 'sql' : kind === 'python' ? language : null}
                label={`${name}, ${kind}`}
                bare
                autoFocus={isEditingMarkdown}
                onRun={isMarkdown ? () => setEditingId(null) : undefined}
                onEscape={isMarkdown ? () => setEditingId(null) : undefined}
                onBlur={isMarkdown ? () => setEditingId((currentId) => (currentId === cell.id ? null : currentId)) : undefined}
                onChange={(source) =>
                  update((cells) => cells.map((other) => (other.id === cell.id ? { ...other, source } : other)))
                }
                onCursorChange={(cursor) => onCursorChange?.({ ...cursor, cell: index + 1 })}
              />
            )}
          </section>
        )
      })}
      <div className="flex justify-center gap-2 pt-1">
        <Button type="button" variant="quiet" size="sm" onClick={() => addCell('python')}>
          <Icon name="plus" />
          Python
        </Button>
        <Button type="button" variant="quiet" size="sm" onClick={() => addCell('sql')}>
          <Icon name="plus" />
          SQL
        </Button>
        <Button type="button" variant="quiet" size="sm" onClick={() => addCell('markdown')}>
          <Icon name="plus" />
          Markdown
        </Button>
      </div>
    </div>
  )
}
