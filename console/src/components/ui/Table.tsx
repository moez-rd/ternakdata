import type { ComponentPropsWithoutRef } from 'react'
import { Icon } from '@/components/Icon'
import { cn } from '@/lib/cn'
import type { SortDirection } from '@/lib/sort'

/**
 * A data table with no box around it: no background, no outer border, no rounded corners. A
 * 2px rule under the header and 1px between rows. Narrow screens scroll it sideways.
 */
export function Table({ className, ...props }: ComponentPropsWithoutRef<'table'>) {
  return (
    <div className="overflow-x-auto">
      <table
        className={cn('m-0 w-full border-separate border-spacing-0 rounded-none border-0 bg-transparent', className)}
        {...props}
      />
    </div>
  )
}

export function TableHead(props: ComponentPropsWithoutRef<'thead'>) {
  return <thead {...props} />
}

export function TableBody(props: ComponentPropsWithoutRef<'tbody'>) {
  return <tbody {...props} />
}

export function TableRow(props: ComponentPropsWithoutRef<'tr'>) {
  return <tr {...props} />
}

/**
 * A column header. With `onSort` it is a button: arrows show the order, and the sorted
 * column's header is in the accent color. `sort` is this column's direction, if it is the
 * sorted one.
 */
export function TableColumnHeader({
  sort,
  onSort,
  className,
  children,
  ...props
}: ComponentPropsWithoutRef<'th'> & {
  sort?: SortDirection
  onSort?: () => void
}) {
  return (
    <th
      scope="col"
      aria-sort={onSort ? (sort ?? 'none') : undefined}
      className={cn(
        'border-b-2 border-border px-4 py-2.5 text-left align-bottom text-sm font-semibold whitespace-nowrap text-muted',
        className,
      )}
      {...props}
    >
      {onSort ? (
        <button
          type="button"
          onClick={onSort}
          className={cn(
            '-mx-1 inline-flex items-center gap-1 rounded-sm px-1 font-semibold focus-visible:outline-2 focus-visible:outline-accent',
            sort ? 'text-accent' : 'hover:text-text',
          )}
        >
          {children}
          <Icon
            name={sort === 'ascending' ? 'move-up' : sort === 'descending' ? 'move-down' : 'sort'}
            size={14}
          />
        </button>
      ) : (
        children
      )}
    </th>
  )
}

const cellStyles = 'border-b border-border px-4 py-2.5 align-middle [tr:last-child>&]:border-b-0'

/** A cell. `mono` sets the code font, for names, paths and ids. */
export function TableCell({ mono, className, ...props }: ComponentPropsWithoutRef<'td'> & { mono?: boolean }) {
  return <td className={cn(cellStyles, mono && 'font-mono text-code', className)} {...props} />
}

/** The cell that names the row, such as its name column: a `<th scope="row">`. */
export function TableRowHeader({ mono, className, ...props }: ComponentPropsWithoutRef<'th'> & { mono?: boolean }) {
  return (
    <th
      scope="row"
      className={cn(cellStyles, 'text-left text-base font-medium text-text', mono && 'font-mono text-code', className)}
      {...props}
    />
  )
}
