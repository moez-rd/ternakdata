import { useMemo, useState, type ReactNode } from 'react'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'
import { FilterInput } from '@/components/ui/FilterInput'
import {
  Table,
  TableBody,
  TableCell,
  TableColumnHeader,
  TableHead,
  TableRow,
  TableRowHeader,
} from '@/components/ui/Table'
import { Tabs, type TabLink } from '@/components/ui/Tabs'
import { nextSort, sortRows, type Sort, type SortValue } from '@/lib/sort'

export interface ListColumn<T> {
  header: string
  cell: (row: T) => ReactNode
  /** The value the column sorts by; a column without it does not sort. */
  sortValue?: (row: T) => SortValue
  /** The row's name: rendered as the row header (`<th scope="row">`). One column has it. */
  rowHeader?: boolean
  /** The column's share of the table, as a CSS width: '22%'. */
  width?: string
}

/**
 * The List template: a full-width page of one kind of object. A header (breadcrumb, title,
 * "Create X"), a filter and the count, then a table sorted in the browser. `empty` stands in
 * when there is nothing yet; "No matches" when the filter hides every row. A page with more
 * than one kind has `tabs`, each a route with a list of its own.
 */
export function ListPage<T>({
  breadcrumb,
  title,
  action,
  tabs,
  banner,
  noun,
  rows,
  columns,
  rowKey,
  filterText,
  filterPlaceholder,
  initialSort,
  empty,
}: {
  breadcrumb: BreadcrumbItem[]
  title: string
  /** The primary action, a "Create X" button or link. */
  action?: ReactNode
  /** The kinds the page lists, when more than one; the title names the tab list. */
  tabs?: TabLink[]
  /** A message above the list, such as the dismissible success banner after a create. */
  banner?: ReactNode
  /** What a row is, for the count and the filter's name: ['ingestion', 'ingestions']. */
  noun: [singular: string, plural: string]
  rows: T[]
  columns: ListColumn<T>[]
  rowKey: (row: T) => string
  /** The text the filter searches, such as the name and the connection. */
  filterText: (row: T) => string
  filterPlaceholder?: string
  initialSort?: Sort<number>
  /** An `EmptyState` for when there are no rows at all. */
  empty: ReactNode
}) {
  const [filter, setFilter] = useState('')
  const [sort, setSort] = useState<Sort<number> | undefined>(initialSort)

  const shown = useMemo(() => {
    const needle = filter.trim().toLowerCase()
    const kept = needle ? rows.filter((row) => filterText(row).toLowerCase().includes(needle)) : rows
    const sortValue = sort && columns[sort.column]?.sortValue
    if (!sort || !sortValue) {
      return kept
    }
    return sortRows(kept, sortValue, sort.direction)
  }, [rows, columns, filter, filterText, sort])


  const [singular, plural] = noun
  const count =
    shown.length === rows.length
      ? `${rows.length} ${rows.length === 1 ? singular : plural}`
      : `${shown.length} of ${rows.length} ${plural}`

  return (
    <div className="flex flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
      {tabs ? (
        <header className="-mx-8 flex flex-col gap-3 border-b border-border px-8 max-md:-mx-4 max-md:px-4">
          <TemplateHeader breadcrumb={breadcrumb} title={title} actions={action} />
          <Tabs label={title} tabs={tabs} />
        </header>
      ) : (
        <TemplateHeader breadcrumb={breadcrumb} title={title} actions={action} />
      )}
      {banner}
      {rows.length === 0 ? (
        empty
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <FilterInput
              label={`Filter ${plural}`}
              value={filter}
              onChange={setFilter}
              placeholder={filterPlaceholder}
              className="w-80 max-w-full"
            />
            <span role="status" className="text-sm text-muted">
              {count}
            </span>
          </div>
          {shown.length === 0 ? (
            <EmptyState
              title="No matches"
              action={
                <Button type="button" variant="quiet" onClick={() => setFilter('')}>
                  Clear filter
                </Button>
              }
            >
              No {plural} match “{filter.trim()}”.
            </EmptyState>
          ) : (
            <Table className="min-w-[48rem]">
              <TableHead>
                <TableRow>
                  {columns.map((column, index) => (
                    <TableColumnHeader
                      key={column.header}
                      style={{ width: column.width }}
                      sort={sort?.column === index ? sort.direction : undefined}
                      onSort={column.sortValue ? () => setSort((current) => nextSort(current, index)) : undefined}
                    >
                      {column.header}
                    </TableColumnHeader>
                  ))}
                </TableRow>
              </TableHead>
              <TableBody>
                {shown.map((row) => (
                  <TableRow key={rowKey(row)}>
                    {columns.map((column) =>
                      column.rowHeader ? (
                        <TableRowHeader key={column.header}>
                          {column.cell(row)}
                        </TableRowHeader>
                      ) : (
                        <TableCell key={column.header}>
                          {column.cell(row)}
                        </TableCell>
                      ),
                    )}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </>
      )}
    </div>
  )
}

