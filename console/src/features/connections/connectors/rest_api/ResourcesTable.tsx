import type { RestResource } from '@/api/client'
import type { Values } from '@/lib/jsonSchema'
import { MODE_LABELS } from '@/features/connections/modes'

/** An ingestion's REST API resources, landing in `into` (catalog.namespace). */
export function ResourcesTable({ source, into }: { source: Values; into: string }) {
  const resources = (source.resources ?? []) as RestResource[]

  return (
    <table>
      <thead>
        <tr>
          <th>Table</th>
          <th>Path</th>
          <th>Mode</th>
          <th>Primary key</th>
          <th>Cursor</th>
        </tr>
      </thead>
      <tbody>
        {resources.map((resource) => (
          <tr key={resource.name}>
            <td>
              <code>
                {into}.{resource.name}
              </code>
            </td>
            <td>
              <code className="wrap-anywhere">{resource.path}</code>
            </td>
            <td>{MODE_LABELS[resource.mode]}</td>
            <td>{resource.primary_key.length > 0 ? resource.primary_key.join(', ') : '—'}</td>
            <td>
              {resource.cursor ? (
                <>
                  {resource.cursor.field} as <code>{resource.cursor.param}</code>
                </>
              ) : (
                '—'
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
