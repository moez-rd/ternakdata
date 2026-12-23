import { Fragment, useContext, useEffect, useRef, useState, type ButtonHTMLAttributes } from 'react'
import { CellFrame } from '@/components/CellFrame'
import { Icon, type IconName } from '@/components/Icon'
import { Markdown } from '@/components/Markdown'
import { EXPLORER_PANEL } from '@/components/templates/Explorer'
import { Banner } from '@/components/ui/Banner'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { CodeMirror } from '@/features/workspaces/editors/CodeMirror'
import { NameTargetContext } from '@/features/workspaces/editors/nameTarget'
import type { EditorProps } from '@/features/workspaces/editors/types'
import { cn } from '@/lib/cn'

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

/** The kinds the buttons between the cells add. */
const ADDED_KINDS = CELL_KINDS.filter(({ value }) => value !== 'raw')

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

/** What takes the focus once the cells have changed: a cell's content, or one of its buttons. */
type FocusTarget = { id: string; action?: 'up' | 'down' }

function focusCell(root: HTMLElement | null, { id, action }: FocusTarget) {
  const cell = root?.querySelector(`[data-cell="${CSS.escape(id)}"]`)
  const button =
    action &&
    (cell?.querySelector<HTMLElement>(`[data-action="${action}"]:not(:disabled)`) ??
      // At the top or the bottom: the other way is still open.
      cell?.querySelector<HTMLElement>('[data-action]:not(:disabled)'))
  ;(button || cell?.querySelector<HTMLElement>('.cm-content, [data-markdown]'))?.focus()
}

/**
 * A Jupyter notebook as cells to edit, in order. At rest it shows only the cells: their
 * buttons, and those that add a cell, come with the pointer or the focus. Cells are not run
 * here, and the control plane keeps no outputs.
 */
export function NotebookEditor({ initial, fileType, label, onChange, onCursorChange }: EditorProps) {
  const [notebook, setNotebook] = useState(() => parse(initial))
  const [editingId, setEditingId] = useState<string | null>(null)
  /** The cell that has, or last had, the focus. */
  const [selectedId, setSelectedId] = useState<string | null>(null)
  /** The code cell just added, whose editor takes the focus as it opens. */
  const [addedId, setAddedId] = useState<string | null>(null)
  const current = useRef(notebook)
  const root = useRef<HTMLDivElement>(null)
  const nextFocus = useRef<FocusTarget | null>(null)
  const names = useContext(NameTargetContext)
  const isReadable = notebook !== null
  useEffect(() => (isReadable ? names?.addNotebook() : undefined), [names, isReadable])

  useEffect(() => {
    if (nextFocus.current) {
      focusCell(root.current, nextFocus.current)
      nextFocus.current = null
    }
  }, [notebook, editingId])

  if (!notebook) {
    return (
      <Banner tone="warn">
        This notebook cannot be read: its content is not a notebook. Save it again from
        another editor.
      </Banner>
    )
  }
  const cells = notebook.cells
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

  function addCell(kind: CellKind, at: number) {
    const cell = newCell(kind)
    update((cells) => [...cells.slice(0, at), cell, ...cells.slice(at)])
    if (kind === 'markdown') {
      setEditingId(cell.id)
    } else {
      setAddedId(cell.id)
    }
  }

  function deleteCell(index: number, id: string) {
    const next = cells[index + 1] ?? cells[index - 1]
    nextFocus.current = next ? { id: next.id } : null
    update((cells) => cells.filter((_, at) => at !== index))
    setEditingId((currentId) => (currentId === id ? null : currentId))
  }

  function move(index: number, by: -1 | 1) {
    // Moving a cell in the page takes the focus from its buttons.
    nextFocus.current = { id: cells[index]!.id, action: by < 0 ? 'up' : 'down' }
    update((cells) => {
      const next = [...cells]
      const [cell] = next.splice(index, 1)
      next.splice(index + by, 0, cell)
      return next
    })
  }

  /** Shows the markdown again, with the focus on it: its editor goes away. */
  function endEditing(id: string) {
    nextFocus.current = { id }
    setEditingId(null)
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
    <div
      ref={root}
      role="group"
      aria-label={label}
      className="min-h-full bg-code-bg pt-9 pr-7 pb-48 pl-3 max-md:pr-3 max-md:pb-32 max-md:pl-0 [@media(hover:none)]:pt-12"
    >
      {cells.length === 0 && <p className="text-center text-muted">No cells yet.</p>}
      {cells.map((cell, index) => {
        const name = `Cell ${index + 1}`
        const kind = kindOf(cell)
        const isMarkdown = kind === 'markdown'
        const isEditingMarkdown = isMarkdown && editingId === cell.id
        const content = sourceText(cell.source)
        const isSelected = selectedId === cell.id

        return (
          <Fragment key={cell.id}>
            <CellFrame
              data-cell={cell.id}
              data-selected={isSelected || undefined}
              aria-label={name}
              number={String(index + 1)}
              sql={kind === 'sql'}
              quiet={isMarkdown}
              onFocus={() => {
                setSelectedId(cell.id)
                setEditingId((currentId) => (currentId === cell.id ? currentId : null))
              }}
              controls={
                <>
                  {isMarkdown && (
                    <CellButton
                      icon={isEditingMarkdown ? 'check' : 'rename'}
                      label={isEditingMarkdown ? `Preview ${name.toLowerCase()}` : `Edit ${name.toLowerCase()}`}
                      title={isEditingMarkdown ? 'Done editing' : 'Edit markdown'}
                      onMouseDown={(event) => event.preventDefault()}
                      onClick={() => (isEditingMarkdown ? endEditing(cell.id) : setEditingId(cell.id))}
                    />
                  )}
                  <Select
                    aria-label={`${name} type`}
                    size="sm"
                    value={kind}
                    onValueChange={(nextKind) => setKind(cell, nextKind)}
                    options={CELL_KINDS}
                    className="border-transparent bg-transparent text-muted hover:bg-hover hover:text-text pointer-coarse:h-10"
                  />
                  <CellButton
                    icon="move-up"
                    label={`Move ${name.toLowerCase()} up`}
                    title="Move up"
                    data-action="up"
                    disabled={index === 0}
                    onClick={() => move(index, -1)}
                  />
                  <CellButton
                    icon="move-down"
                    label={`Move ${name.toLowerCase()} down`}
                    title="Move down"
                    data-action="down"
                    disabled={index === cells.length - 1}
                    onClick={() => move(index, 1)}
                  />
                  <CellButton
                    icon="delete"
                    label={`Delete ${name.toLowerCase()}`}
                    title="Delete cell"
                    className="hover:not-disabled:text-danger"
                    onClick={() => deleteCell(index, cell.id)}
                  />
                </>
              }
            >
              {isMarkdown && !isEditingMarkdown ? (
                <div
                  data-markdown
                  role="group"
                  aria-label={`${name}, markdown. Press Enter to edit`}
                  tabIndex={0}
                  onDoubleClick={() => setEditingId(cell.id)}
                  onKeyDown={(event) => {
                    // Not Enter on a link in the text.
                    if (event.key === 'Enter' && event.target === event.currentTarget) {
                      event.preventDefault()
                      setEditingId(cell.id)
                    }
                  }}
                  className="min-h-9 cursor-text px-3.5 py-2 outline-none"
                >
                  {content.trim() ? (
                    <Markdown>{content}</Markdown>
                  ) : (
                    <p className="m-0 text-sm text-muted italic">Empty markdown: double-click to edit</p>
                  )}
                </div>
              ) : (
                <CodeMirror
                  // A new kind is a new editor: the highlighting is set when it is made.
                  key={kind}
                  initial={content}
                  language={kind === 'sql' ? 'sql' : kind === 'python' ? language : null}
                  label={`${name}, ${kind}`}
                  name={name}
                  cell
                  autoFocus={isEditingMarkdown || addedId === cell.id}
                  onRun={isMarkdown ? () => endEditing(cell.id) : undefined}
                  onEscape={isMarkdown ? () => endEditing(cell.id) : undefined}
                  onBlur={
                    isMarkdown
                      ? (to) => {
                          // The catalog panel puts names in this cell, so it stays open meanwhile.
                          if (!to?.closest(`[${EXPLORER_PANEL}]`)) {
                            setEditingId((currentId) => (currentId === cell.id ? null : currentId))
                          }
                        }
                      : undefined
                  }
                  onChange={(source) =>
                    update((cells) => cells.map((other) => (other.id === cell.id ? { ...other, source } : other)))
                  }
                  onCursorChange={(cursor) => onCursorChange?.({ ...cursor, cell: index + 1 })}
                />
              )}
            </CellFrame>
            {index < cells.length - 1 && (
              <div
                className={cn(
                  'group/gap relative ml-12 flex h-6 items-center justify-center max-md:ml-[2.375rem] pointer-coarse:h-9',
                  // A line through the middle, behind the buttons.
                  'before:absolute before:inset-x-0 before:top-1/2 before:border-t before:border-border before:opacity-0 hover:before:opacity-100 focus-within:before:opacity-100',
                )}
              >
                <AddButtons
                  where={` after ${name.toLowerCase()}`}
                  onAdd={(kind) => addCell(kind, index + 1)}
                  className={cn(
                    'pointer-events-none opacity-0 transition-opacity group-focus-within/gap:pointer-events-auto group-focus-within/gap:opacity-100 group-hover/gap:pointer-events-auto group-hover/gap:opacity-100',
                    isSelected && '[@media(hover:none)]:pointer-events-auto [@media(hover:none)]:opacity-100',
                  )}
                />
              </div>
            )}
          </Fragment>
        )
      })}
      <AddButtons where="" onAdd={(kind) => addCell(kind, cells.length)} className="mt-4 ml-12 max-md:ml-[2.375rem]" />
    </div>
  )
}

/** One of the buttons on a cell's edge. */
function CellButton({
  icon,
  label,
  className,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { icon: IconName; label: string; 'data-action'?: 'up' | 'down' }) {
  return (
    <Button
      type="button"
      variant="quiet"
      size="sm"
      iconOnly
      aria-label={label}
      className={cn(
        'border-transparent text-muted hover:not-disabled:bg-hover hover:not-disabled:text-text pointer-coarse:size-10',
        className,
      )}
      {...props}
    >
      <Icon name={icon} />
    </Button>
  )
}

/** Adds a cell of each kind; `where` tells assistive technology the place. */
function AddButtons({
  where,
  onAdd,
  className,
}: {
  where: string
  onAdd: (kind: CellKind) => void
  className?: string
}) {
  return (
    <div className={cn('relative flex flex-wrap justify-center gap-2', className)}>
      {ADDED_KINDS.map(({ value, label }) => (
        <Button
          key={value}
          type="button"
          variant="quiet"
          size="sm"
          aria-label={`Add ${label} cell${where}`}
          className="bg-code-bg text-muted hover:not-disabled:border-accent hover:not-disabled:bg-code-bg hover:not-disabled:text-accent pointer-coarse:h-9"
          onClick={() => onAdd(value)}
        >
          <Icon name="plus" />
          {label}
        </Button>
      ))}
    </div>
  )
}
