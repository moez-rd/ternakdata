import type { PipelineTable, SourceTable } from '../api/client'

/** Column names that usually grow when a row changes, to suggest as the cursor. */
const CURSOR_NAMES = ['updated_at', 'modified_at', 'last_modified', 'updated', 'changed_at']

/** How to copy a table, at first: merged when it can be, else copied whole. */
export function suggestTable(table: SourceTable): PipelineTable {
  const cursor = table.columns.find((column) => CURSOR_NAMES.includes(column.name))?.name
  if (table.primary_key.length > 0 && cursor) {
    return { name: table.name, mode: 'merge', primary_key: table.primary_key, cursor }
  }
  return { name: table.name, mode: 'replace', primary_key: table.primary_key, cursor: null }
}

/** Why the runner would refuse this table, or null. The API checks the same. */
export function tableProblem(table: PipelineTable): string | null {
  if (table.mode === 'merge' && table.primary_key.length === 0) {
    return 'merge needs a primary key'
  }
  if (table.mode === 'merge' && !table.cursor) {
    return 'merge needs a cursor'
  }
  return null
}
