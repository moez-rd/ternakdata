export type SortDirection = 'ascending' | 'descending'

/** What a column sorts by. Empty values (null, undefined, '') go last in either direction. */
export type SortValue = string | number | null | undefined

/** A table's sort: which column, by its key, and which way. */
export interface Sort<K extends string | number = string | number> {
  column: K
  direction: SortDirection
}

/** A click on a column header: the same column flips, another starts ascending. */
export function nextSort<K extends string | number>(current: Sort<K> | undefined, column: K): Sort<K> {
  return current?.column === column
    ? { column, direction: current.direction === 'ascending' ? 'descending' : 'ascending' }
    : { column, direction: 'ascending' }
}

/** A sorted copy: numbers by value, text by locale with digits as numbers. */
export function sortRows<T>(rows: T[], value: (row: T) => SortValue, direction: SortDirection): T[] {
  const factor = direction === 'ascending' ? 1 : -1
  return [...rows].sort((a, b) => compare(value(a), value(b), factor))
}

function compare(a: SortValue, b: SortValue, factor: 1 | -1) {
  const aEmpty = a === null || a === undefined || a === ''
  const bEmpty = b === null || b === undefined || b === ''
  if (aEmpty || bEmpty) return aEmpty === bEmpty ? 0 : aEmpty ? 1 : -1
  if (typeof a === 'number' && typeof b === 'number') return (a - b) * factor
  return String(a).localeCompare(String(b), undefined, { numeric: true }) * factor
}
