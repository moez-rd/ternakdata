import { useRef, useState } from 'react'
import { CodeMirror } from '@/components/editors/CodeMirror'
import type { EditorProps } from '@/components/editors/types'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { Notice } from '@/components/ui/Notice'

// nbformat 4, as far as this editor touches it; every other field is kept as it is.
type CellType = 'code' | 'markdown' | 'raw'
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

const CELL_TYPES: { value: CellType; label: string }[] = [
  { value: 'code', label: 'Code' },
  { value: 'markdown', label: 'Markdown' },
  { value: 'raw', label: 'Raw' },
]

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

function newCell(cellType: CellType, source = ''): Cell {
  const cell: Cell = { id: newId(), cell_type: cellType, source, metadata: {} }
  return cellType === 'code' ? { ...cell, outputs: [], execution_count: null } : cell
}

/**
 * A Jupyter notebook as cells to edit, in order. Cells are not run here, and the control
 * plane keeps no outputs.
 */
export function NotebookEditor({ initial, fileType, label, onChange }: EditorProps) {
  const [notebook, setNotebook] = useState(() => parse(initial))
  const current = useRef(notebook)

  if (!notebook) {
    return (
      <Notice icon="warning">
        This notebook cannot be read: its content is not a notebook. Save it again from
        another editor.
      </Notice>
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

  function move(index: number, by: number) {
    update((cells) => {
      const next = [...cells]
      const [cell] = next.splice(index, 1)
      next.splice(index + by, 0, cell)
      return next
    })
  }

  function setType(cell: Cell, cellType: CellType) {
    // A cell of the new type with the same id and text: code cells alone have outputs.
    const changed = { ...newCell(cellType, sourceText(cell.source)), id: cell.id, metadata: cell.metadata }
    update((cells) => cells.map((other) => (other.id === cell.id ? changed : other)))
  }

  return (
    <div className="flex flex-col gap-3" aria-label={label} role="group">
      {notebook.cells.length === 0 && <p className="text-muted">No cells yet.</p>}
      {notebook.cells.map((cell, index) => {
        const name = `Cell ${index + 1}`
        return (
          <section key={cell.id} aria-label={name} className="rounded-md border border-border bg-bg p-2">
            <div className="mb-2 flex flex-wrap items-center gap-2 text-sm">
              <span className="font-mono text-muted">[{index + 1}]</span>
              <select
                aria-label={`${name} type`}
                value={cell.cell_type}
                onChange={(event) => setType(cell, event.target.value as CellType)}
                className="py-1!"
              >
                {CELL_TYPES.map((type) => (
                  <option key={type.value} value={type.value}>
                    {type.label}
                  </option>
                ))}
              </select>
              <span className="ml-auto flex gap-1">
                <Button
                  type="button"
                  variant="quiet"
                  aria-label={`Move ${name.toLowerCase()} up`}
                  disabled={index === 0}
                  onClick={() => move(index, -1)}
                >
                  <Icon name="move-up" />
                </Button>
                <Button
                  type="button"
                  variant="quiet"
                  aria-label={`Move ${name.toLowerCase()} down`}
                  disabled={index === notebook.cells.length - 1}
                  onClick={() => move(index, 1)}
                >
                  <Icon name="move-down" />
                </Button>
                <Button
                  type="button"
                  variant="quiet"
                  aria-label={`Delete ${name.toLowerCase()}`}
                  onClick={() => update((cells) => cells.filter((_, at) => at !== index))}
                >
                  <Icon name="delete" />
                </Button>
              </span>
            </div>
            <CodeMirror
              // A new type is a new editor: the highlighting is set when it is made.
              key={cell.cell_type}
              initial={sourceText(cell.source)}
              language={cell.cell_type === 'code' ? language : null}
              label={`${name}, ${cell.cell_type}`}
              onChange={(source) =>
                update((cells) => cells.map((other) => (other.id === cell.id ? { ...other, source } : other)))
              }
            />
          </section>
        )
      })}
      <div className="flex gap-2">
        <Button type="button" variant="quiet" onClick={() => update((cells) => [...cells, newCell('code')])}>
          <Icon name="plus" />
          Code cell
        </Button>
        <Button
          type="button"
          variant="quiet"
          onClick={() => update((cells) => [...cells, newCell('markdown')])}
        >
          <Icon name="plus" />
          Markdown cell
        </Button>
      </div>
    </div>
  )
}
