import type { PipelineTable, SourceTable } from '../api/client'
import { useSourceTables } from '../api/connections'
import { suggestTable, tableProblem } from '../lib/tables'
import { Button } from './Button'
import { ErrorMessage } from './ErrorMessage'
import { Notice } from './Notice'

type Mode = PipelineTable['mode']

const MODES: { value: Mode; label: string }[] = [
  { value: 'replace', label: 'replace: copy it all' },
  { value: 'append', label: 'append: add rows' },
  { value: 'merge', label: 'merge: upsert changes' },
]

/**
 * Picks the tables of a connection's schema to copy, and how. Reads them live from the
 * database, so only owners can use it (it uses the connection's password).
 */
export function TablePicker({
  projectSlug,
  connection,
  schema,
  value,
  onChange,
}: {
  projectSlug: string
  connection: string
  schema: string
  value: PipelineTable[]
  onChange: (tables: PipelineTable[]) => void
}) {
  const ready = connection !== '' && /^[A-Za-z_][A-Za-z0-9_]*$/.test(schema)
  const source = useSourceTables(projectSlug, connection, schema, ready)

  function toggle(table: SourceTable, on: boolean) {
    onChange(
      on ? [...value, suggestTable(table)] : value.filter((chosen) => chosen.name !== table.name),
    )
  }

  function change(name: string, change: Partial<PipelineTable>) {
    onChange(value.map((chosen) => (chosen.name === name ? { ...chosen, ...change } : chosen)))
  }

  if (!ready) {
    return <p className="text-muted">Choose a connection and a schema to see its tables.</p>
  }
  if (source.isPending) {
    return <p className="text-muted">Reading the tables of {schema}…</p>
  }
  if (source.isError) {
    return <ErrorMessage error={source.error} />
  }
  // Tables chosen before that the source no longer has (or the user may no longer read).
  const missing = value.filter((chosen) => !source.data.some((t) => t.name === chosen.name))

  return (
    <>
      {source.data.length === 0 && (
        <p className="text-muted">
          No tables in <code>{schema}</code> that the connection's user may read.
        </p>
      )}
      {source.data.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Copy</th>
              <th>Table</th>
              <th>Mode</th>
              <th>Primary key</th>
              <th>Cursor</th>
            </tr>
          </thead>
          <tbody>
            {source.data.map((table) => {
              const chosen = value.find((t) => t.name === table.name)
              const problem = chosen && tableProblem(chosen)
              return (
                <tr key={table.name}>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={`Copy ${table.name}`}
                      checked={chosen !== undefined}
                      onChange={(event) => toggle(table, event.target.checked)}
                    />
                  </td>
                  <td>
                    <code>{table.name}</code>
                    {problem && <div className="text-danger">{problem}</div>}
                  </td>
                  <td>
                    <select
                      aria-label={`Mode of ${table.name}`}
                      disabled={!chosen}
                      value={chosen?.mode ?? 'replace'}
                      onChange={(event) => {
                        const mode = event.target.value as Mode
                        change(table.name, mode === 'replace' ? { mode, cursor: null } : { mode })
                      }}
                    >
                      {MODES.map((mode) => (
                        <option key={mode.value} value={mode.value}>
                          {mode.label}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td>
                    {table.primary_key.length > 0 ? (
                      <code>{table.primary_key.join(', ')}</code>
                    ) : (
                      <span className="text-muted">none</span>
                    )}
                  </td>
                  <td>
                    <select
                      aria-label={`Cursor of ${table.name}`}
                      disabled={!chosen || chosen.mode === 'replace'}
                      value={chosen?.cursor ?? ''}
                      onChange={(event) =>
                        change(table.name, { cursor: event.target.value || null })
                      }
                    >
                      <option value="">none</option>
                      {table.columns.map((column) => (
                        <option key={column.name} value={column.name}>
                          {column.name} ({column.type})
                        </option>
                      ))}
                    </select>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}
      {missing.length > 0 && (
        <Notice>
          <p>
            Not in <code>{schema}</code>, or not readable by the connection's user:{' '}
            {missing.map((t) => t.name).join(', ')}. Runs fail while the pipeline lists them.
          </p>
          <Button
            type="button"
            variant="quiet"
            onClick={() => onChange(value.filter((chosen) => !missing.includes(chosen)))}
          >
            Remove them
          </Button>
        </Notice>
      )}
      <p className="text-muted">
        A cursor is a column that grows when a row is added or changed, such as{' '}
        <code>updated_at</code>: each run then copies only rows past the last run's cursor.
      </p>
    </>
  )
}
