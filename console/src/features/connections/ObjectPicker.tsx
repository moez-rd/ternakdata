import { useState, type FormEvent, type ReactNode } from 'react'
import type { SourceConnector, SourceObject } from '@/api/client'
import { useSourceObjects } from '@/features/connections/api'
import { can } from '@/features/connections/api'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Checkbox } from '@/components/ui/Checkbox'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Banner } from '@/components/ui/Banner'
import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
import { Select } from '@/components/ui/Select'
import { suggestItem, type Item } from '@/features/connections/items'
import { itemSchema, titleOf, unwrapNullable, type JsonSchema, type Values } from '@/lib/jsonSchema'
import { modeOptions } from '@/features/connections/modes'

/**
 * Picks the objects (tables) of a connection to copy, and how, for connectors with the
 * list_objects capability. Reads them live from the system, within the source's scope (such
 * as a schema), so only owners can use it: it uses the connection's secret.
 */
export function ObjectPicker({
  project,
  connection,
  connector,
  source,
  onChange,
}: {
  project: string
  connection: string
  connector: SourceConnector
  source: Values
  onChange: (source: Values) => void
}) {
  const itemsField = connector.source_items
  const scopeField = connector.source_scope
  const scope = scopeField ? String(source[scopeField] ?? '') : undefined
  const item = itemSchema(connector.source_schema as JsonSchema, itemsField)
  const properties = item.properties ?? {}
  const chosen = (source[itemsField] ?? []) as Item[]
  const objects = useSourceObjects(project, connection, scope, connection !== '' && scope !== '')
  const incremental = can(connector, 'incremental') && 'cursor' in properties

  const setItems = (items: Item[]) => onChange({ ...source, [itemsField]: items })
  const change = (name: string, change: Partial<Item>) =>
    setItems(chosen.map((it) => (it.name === name ? { ...it, ...change } : it)))

  function toggle(object: SourceObject, on: boolean) {
    setItems(
      on
        ? [...chosen, suggestItem(object, item, connector.capabilities)]
        : chosen.filter((it) => it.name !== object.name),
    )
  }

  let listed: ReactNode
  if (connection === '' || scope === '') {
    listed = <p className="text-muted">Choose a connection to see its tables.</p>
  } else if (objects.isPending) {
    listed = <p className="text-muted">Reading the tables…</p>
  } else if (objects.isError) {
    listed = <ErrorMessage error={objects.error} />
  } else {
    // Items chosen before that the source no longer has (or the user may no longer read).
    const missing = chosen.filter((it) => !objects.data.some((o) => o.name === it.name))
    listed = (
      <>
        {objects.data.length === 0 && (
          <p className="text-muted">No tables here that the connection's user may read.</p>
        )}
        {objects.data.length > 0 && (
          <div className="overflow-x-auto">
            {/* Fixed columns, so picking a table does not move the others. */}
            <table className="mt-0 min-w-[38rem] table-fixed">
              <thead>
                <tr>
                  <th className="w-16">Copy</th>
                  <th>Table</th>
                  {'mode' in properties && <th className="w-40">Mode</th>}
                  {'primary_key' in properties && <th>Primary key</th>}
                  {incremental && <th className="w-44">Cursor</th>}
                </tr>
              </thead>
              <tbody>
                {objects.data.map((object) => {
                  const picked = chosen.find((it) => it.name === object.name)
                  return (
                    <tr key={object.name}>
                      <td>
                        <Checkbox
                          aria-label={`Copy ${object.name}`}
                          checked={picked !== undefined}
                          onCheckedChange={(checked) => toggle(object, checked)}
                        />
                      </td>
                      <td className="break-words">
                        <code>{object.name}</code>
                      </td>
                      {'mode' in properties && (
                        <td>
                          <Select
                            aria-label={`Mode of ${object.name}`}
                            className="w-full min-w-0"
                            disabled={!picked}
                            value={picked?.mode ?? 'replace'}
                            onValueChange={(mode) =>
                              change(
                                object.name,
                                mode === 'replace' && incremental ? { mode, cursor: null } : { mode },
                              )
                            }
                            options={modeOptions(connector.capabilities)}
                          />
                        </td>
                      )}
                      {'primary_key' in properties && (
                        <td className="break-words">
                          {object.primary_key.length > 0 ? (
                            <code>{object.primary_key.join(', ')}</code>
                          ) : (
                            <span className="text-muted">none</span>
                          )}
                        </td>
                      )}
                      {incremental && (
                        <td>
                          <Select
                            aria-label={`Cursor of ${object.name}`}
                            className="w-full min-w-0"
                            disabled={!picked || picked.mode === 'replace'}
                            value={typeof picked?.cursor === 'string' ? picked.cursor : ''}
                            onValueChange={(cursor) => change(object.name, { cursor: cursor || null })}
                            options={[
                              { value: '', label: 'none' },
                              ...object.columns.map((column) => ({
                                value: column.name,
                                label: column.name,
                                detail: column.type,
                              })),
                            ]}
                          />
                        </td>
                      )}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        {missing.length > 0 && (
          <Banner tone="warn">
            <p>
              Not found, or not readable by the connection's user:{' '}
              {missing.map((it) => it.name).join(', ')}. Runs fail while the ingestion lists
              them.
            </p>
            <Button
              type="button"
              variant="quiet"
              onClick={() => setItems(chosen.filter((it) => !missing.includes(it)))}
            >
              Remove them
            </Button>
          </Banner>
        )}
        {incremental && (
          <p className="text-muted">
            A cursor is a column that grows when a row is added or changed, such as{' '}
            <code>updated_at</code>: each run then copies only rows past the last run's cursor.
          </p>
        )}
      </>
    )
  }

  return (
    <>
      {scopeField && (
        <ScopeInput
          connector={connector}
          value={scope ?? ''}
          reading={objects.isFetching}
          onShow={(next) => {
            if (next === scope) {
              void objects.refetch()
            } else {
              // Another scope has other tables.
              onChange({ ...source, [scopeField]: next, [itemsField]: [] })
            }
          }}
        />
      )}
      {listed}
    </>
  )
}

/**
 * The tables a connection may read, with their columns and primary keys, or for a connector
 * that reads files its folders, read live from the system. For connectors with the
 * list_objects capability.
 */
export function ObjectBrowser({
  project,
  connection,
  connector,
}: {
  project: string
  connection: string
  connector: SourceConnector
}) {
  // The scope to list: set when asked, so typing does not query each letter.
  const [shown, setShown] = useState<string | null>(connector.source_scope ? null : '')
  const objects = useSourceObjects(project, connection, shown || undefined, shown !== null)
  const files = connector.reads === 'files'

  return (
    <Card>
      <h2>{files ? 'Folders' : 'Tables'}</h2>
      {connector.source_scope ? (
        <ScopeInput
          connector={connector}
          value={scopeDefault(connector)}
          reading={objects.isFetching}
          onShow={(next) => {
            setShown(next)
            if (next === shown) {
              void objects.refetch()
            }
          }}
        />
      ) : null}
      <ErrorMessage error={objects.error} />
      {objects.data &&
        (objects.data.length === 0 ? (
          <p className="text-muted">
            {files ? 'No folders here.' : 'No tables here that this user may read.'}
          </p>
        ) : files ? (
          <ul className="columns-2 md:columns-3">
            {objects.data.map((object) => (
              <li key={object.name}>
                <code>{object.name}</code>
              </li>
            ))}
          </ul>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Table</th>
                <th>Columns</th>
                <th>Primary key</th>
              </tr>
            </thead>
            <tbody>
              {objects.data.map((object) => (
                <tr key={object.name}>
                  <td>
                    <code>{object.name}</code>
                  </td>
                  <td>
                    {object.columns.map((column, index) => (
                      <span key={column.name}>
                        {index > 0 && ', '}
                        <code>{column.name}</code> <span className="text-muted">{column.type}</span>
                      </span>
                    ))}
                  </td>
                  <td>
                    {object.primary_key.length > 0 ? (
                      <code>{object.primary_key.join(', ')}</code>
                    ) : (
                      <span className="text-muted">none</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ))}
    </Card>
  )
}

/** The source's scope field (such as a schema) and Show tables, which lists within it. */
function ScopeInput({
  connector,
  value,
  reading,
  onShow,
}: {
  connector: SourceConnector
  value: string
  reading: boolean
  onShow: (scope: string) => void
}) {
  const [input, setInput] = useState(value)
  const field = scopeSchema(connector)

  function show(event: FormEvent) {
    event.preventDefault()
    onShow(input)
  }

  return (
    <div className="flex items-end gap-3">
      <Field label={titleOf(connector.source_scope ?? '', field)} className="flex-1">
        <Input
          required
          pattern={field.pattern}
          maxLength={field.maxLength}
          value={input}
          onChange={(event) => setInput(event.target.value)}
          onKeyDown={(event) => {
            // Inside a form, Enter would save it: list the tables instead.
            if (event.key === 'Enter') {
              show(event)
            }
          }}
        />
      </Field>
      <Button type="button" variant="quiet" disabled={reading || input === ''} onClick={show}>
        {reading ? 'Reading…' : 'Show tables'}
      </Button>
    </div>
  )
}

function scopeSchema(connector: SourceConnector): JsonSchema {
  const source = connector.source_schema as JsonSchema
  const field = source.properties?.[connector.source_scope ?? '']
  return field ? unwrapNullable(field, source).schema : {}
}

function scopeDefault(connector: SourceConnector): string {
  const value = scopeSchema(connector).default
  return typeof value === 'string' ? value : ''
}
