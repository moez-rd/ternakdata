import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import type { ReactNode } from 'react'
import type { Ingestion, Run } from '@/api/client'
import { EmptyState } from '@/components/ui/EmptyState'
import { tablesQuery } from '@/features/catalogs/api'
import { tableLink, volumeLink } from '@/features/catalogs/paths'
import { useSourceConnector } from '@/features/connections/api'
import { overrideOf } from '@/features/connections/connectors'
import type { ItemColumn } from '@/features/connections/connectors/types'
import type { Item } from '@/features/connections/items'
import { hiddenDetails } from '@/features/runs/details'
import { DetailsHidden } from '@/features/runs/DetailsHidden'
import { filesResult, ingestionResult } from '@/features/runs/runs'
import {
  formatValue,
  itemSchema,
  titleOf,
  unwrapNullable,
  type JsonSchema,
  type Values,
} from '@/lib/jsonSchema'

/** What an ingestion writes, one row per table or folder: how it is copied, a link to it once
 * it is there, and what its last successful run wrote to it. */
export function ItemsTable({
  project,
  ingestion,
  runs,
}: {
  project: string
  ingestion: Ingestion
  runs: Run[] | undefined
}) {
  const files = ingestion.volume !== null
  const lastRun = runs?.find((run) => run.status === 'succeeded')
  const hidden = lastRun && hiddenDetails(lastRun)
  const wrote = new Map<string, number>(
    lastRun &&
      (files
        ? filesResult(lastRun)?.files.map((item) => [item.name, item.copied])
        : ingestionResult(lastRun)?.tables.map((table) => [table.name, table.rows])),
  )
  const last = (name: string) => (hidden ? 'Hidden' : (wrote.get(name)?.toLocaleString() ?? '—'))
  const lastTitle = files ? 'Files in last run' : 'Rows in last run'
  const title = files ? 'Folders' : 'Tables'

  if (ingestion.source.kind === 'python') {
    // Its code names the tables: only a run tells them.
    return (
      <Section title={title}>
        {hidden ? (
          <DetailsHidden reason={hidden} />
        ) : wrote.size === 0 ? (
          <EmptyState title="No tables yet">
            Its code names the tables. They show here after the first run.
          </EmptyState>
        ) : (
          <Table
            head={['Table', lastTitle]}
            rows={[...wrote.keys()].map((name) => ({
              name,
              cells: [<ItemName project={project} ingestion={ingestion} name={name} />, last(name)],
            }))}
          />
        )}
      </Section>
    )
  }
  return (
    <Section title={title}>
      <ConnectorItems
        project={project}
        ingestion={ingestion}
        first={files ? 'Folder' : 'Table'}
        last={last}
        lastTitle={lastTitle}
      />
      {hidden && <p className="m-0 text-sm text-muted">{hidden}</p>}
    </Section>
  )
}

function ConnectorItems({
  project,
  ingestion,
  first,
  last,
  lastTitle,
}: {
  project: string
  ingestion: Ingestion
  first: string
  last: (name: string) => string
  lastTitle: string
}) {
  const connector = useSourceConnector(ingestion.source.kind)
  const items = ((ingestion.source as Values)[connector.source_items] ?? []) as Item[]
  const columns = overrideOf(connector.kind).itemColumns ?? schemaColumns()

  function schemaColumns(): ItemColumn[] {
    const schema = itemSchema(connector.source_schema as JsonSchema, connector.source_items)
    return Object.entries(schema.properties ?? {})
      .filter(([name]) => name !== 'name')
      .map(([name, property]) => ({
        title: titleOf(name, unwrapNullable(property, schema).schema),
        cell: (item) => formatValue(item[name]),
      }))
  }

  return (
    <Table
      head={[first, ...columns.map((column) => column.title), lastTitle]}
      rows={items.map((item) => ({
        name: item.name,
        cells: [
          <ItemName project={project} ingestion={ingestion} name={item.name} />,
          ...columns.map((column) => column.cell(item)),
          last(item.name),
        ],
      }))}
    />
  )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2 pt-4">
      <h2 className="m-0">{title}</h2>
      {children}
    </section>
  )
}

/** The last column is a number. */
function Table({
  head,
  rows,
}: {
  head: string[]
  rows: { name: string; cells: ReactNode[] }[]
}) {
  return (
    <div className="overflow-x-auto">
      <table className="mt-0 min-w-[36rem]">
        <thead>
          <tr>
            {head.map((title, index) => (
              <th key={title} className={index === head.length - 1 ? 'text-right' : undefined}>
                {title}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(({ name, cells }) => (
            <tr key={name}>
              {cells.map((cell, index) => (
                <td
                  key={head[index]}
                  className={index === cells.length - 1 ? 'text-right tabular-nums' : undefined}
                >
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** A table's name, a link once it exists; or a folder's path in its volume. */
function ItemName({
  project,
  ingestion,
  name,
}: {
  project: string
  ingestion: Ingestion
  name: string
}) {
  const { catalog, namespace, volume, folder } = ingestion
  const tables = useQuery({
    ...tablesQuery(project, catalog, [namespace]),
    enabled: volume === null,
    // The namespace is not there before the first run.
    retry: false,
  })
  if (volume) {
    const path = `${folder}${name}/`
    return (
      <Link {...volumeLink(project, catalog, namespace, volume)} search={{ path }}>
        <span className="wrap-anywhere">{path}</span>
      </Link>
    )
  }
  const text = <span className="wrap-anywhere">{name}</span>
  return tables.data?.some((table) => table === name) ? (
    <Link {...tableLink(project, catalog, [namespace], name)}>{text}</Link>
  ) : (
    text
  )
}
