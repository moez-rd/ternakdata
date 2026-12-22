import type { RestResource } from '@/api/client'
import type { ItemColumn } from '@/features/connections/connectors/types'

/** How each resource of a REST API is read. */
export const resourceColumns: ItemColumn[] = [
  { title: 'Path', cell: (item) => resource(item).path },
  { title: 'Mode', cell: (item) => resource(item).mode },
  { title: 'Primary key', cell: (item) => resource(item).primary_key.join(', ') || '—' },
  {
    title: 'Cursor',
    cell: (item) => {
      const { cursor } = resource(item)
      return cursor ? `${cursor.field} as ${cursor.param}` : '—'
    },
  },
]

const resource = (item: object) => item as RestResource
