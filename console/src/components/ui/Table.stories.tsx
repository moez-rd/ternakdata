import preview from '#.storybook/preview'
import { useState } from 'react'
import { nextSort, sortRows, type Sort } from '@/lib/sort'
import {
  Table,
  TableBody,
  TableCell,
  TableColumnHeader,
  TableHead,
  TableRow,
  TableRowHeader,
} from './Table'

interface CatalogTable {
  name: string
  format: string
  rows: number | null
  size: string
  sizeBytes: number | null
  updated: string
  updatedOrder: number
}

const TABLES: CatalogTable[] = [
  { name: 'orders', format: 'Iceberg', rows: 1_284_910, size: '212 MB', sizeBytes: 212e6, updated: 'Today 10:44', updatedOrder: 6 },
  { name: 'order_items', format: 'Iceberg', rows: 4_902_377, size: '488 MB', sizeBytes: 488e6, updated: 'Today 10:44', updatedOrder: 5 },
  { name: 'customers', format: 'Iceberg', rows: 48_210, size: '9.4 MB', sizeBytes: 9.4e6, updated: 'Yesterday 23:10', updatedOrder: 3 },
  { name: 'products', format: 'Iceberg', rows: 2_318, size: '640 KB', sizeBytes: 640e3, updated: 'Yesterday 23:12', updatedOrder: 4 },
  { name: 'daily_revenue', format: 'View', rows: null, size: '-', sizeBytes: null, updated: 'Mon 16:31', updatedOrder: 1 },
]

type Column = 'name' | 'rows' | 'size' | 'updated'

const SORT_VALUE: Record<Column, (table: CatalogTable) => string | number | null> = {
  name: (table) => table.name,
  rows: (table) => table.rows,
  size: (table) => table.sizeBytes,
  updated: (table) => table.updatedOrder,
}

function Tables({ initialSort }: { initialSort?: Sort<Column> }) {
  const [sort, setSort] = useState(initialSort)
  const shown = sort ? sortRows(TABLES, SORT_VALUE[sort.column], sort.direction) : TABLES
  const header = (column: Column, label: string, className?: string) => (
    <TableColumnHeader
      className={className}
      sort={sort?.column === column ? sort.direction : undefined}
      onSort={() => setSort((current) => nextSort(current, column))}
    >
      {label}
    </TableColumnHeader>
  )
  return (
    <Table>
      <TableHead>
        <TableRow>
          {header('name', 'Name')}
          <TableColumnHeader>Format</TableColumnHeader>
          {header('rows', 'Rows', 'text-right')}
          {header('size', 'Size', 'text-right')}
          {header('updated', 'Updated')}
        </TableRow>
      </TableHead>
      <TableBody>
        {shown.map((table) => (
          <TableRow key={table.name}>
            <TableRowHeader mono>{table.name}</TableRowHeader>
            <TableCell>{table.format}</TableCell>
            <TableCell mono className="text-right">
              {table.rows === null ? '-' : table.rows.toLocaleString('en')}
            </TableCell>
            <TableCell mono className="text-right">
              {table.size}
            </TableCell>
            <TableCell>{table.updated}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

const meta = preview.meta({
  render: () => <Tables initialSort={{ column: 'name', direction: 'ascending' }} />,
})

/**
 * Tables in `main.raw.shop`, sorted by name. Name, Rows, Size and Updated sort: click a
 * header; the sorted one turns accent, its arrow shows the order. Empty values go last.
 */
export const Sorted = meta.story()

/** Sorted by size, largest first. */
export const Descending = meta.story({
  render: () => <Tables initialSort={{ column: 'size', direction: 'descending' }} />,
})

/** No column sorts: a plain table. */
export const Plain = meta.story({
  render: () => (
    <Table>
      <TableHead>
        <TableRow>
          <TableColumnHeader>Key</TableColumnHeader>
          <TableColumnHeader>Value</TableColumnHeader>
        </TableRow>
      </TableHead>
      <TableBody>
        <TableRow>
          <TableRowHeader>Connection</TableRowHeader>
          <TableCell>shop_db</TableCell>
        </TableRow>
        <TableRow>
          <TableRowHeader>Target</TableRowHeader>
          <TableCell mono>main.raw.shop</TableCell>
        </TableRow>
        <TableRow>
          <TableRowHeader>Schedule</TableRowHeader>
          <TableCell>-</TableCell>
        </TableRow>
      </TableBody>
    </Table>
  ),
})
