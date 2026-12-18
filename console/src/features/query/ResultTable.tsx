import type { ReactNode } from 'react'
import type { QueryResult } from '@/api/client'
import { Card } from '@/components/ui/Card'

/** The rows of a query or an endpoint call. `whenTruncated` says how to get the rest. */
export function ResultTable({
  result,
  whenTruncated,
}: {
  result: QueryResult
  whenTruncated: ReactNode
}) {
  const count = result.rows.length

  return (
    <Card>
      <p className="mt-0 text-muted">
        {result.truncated ? (
          <>
            The first {count.toLocaleString()} rows; there are more. {whenTruncated}
          </>
        ) : (
          `${count.toLocaleString()} ${count === 1 ? 'row' : 'rows'}`
        )}
      </p>
      {count > 0 && (
        <div className="max-h-[60vh] overflow-auto rounded-md border border-border">
          <table className="m-0 rounded-none border-none">
            <thead>
              <tr>
                {result.columns.map((column, index) => (
                  <th key={index} className="sticky top-0 whitespace-nowrap bg-surface">
                    {column.name} <small className="font-normal">{column.type}</small>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {result.rows.map((row, rowIndex) => (
                <tr key={rowIndex}>
                  {row.map((value, index) => (
                    <td key={index} className="whitespace-nowrap tabular-nums">
                      <Value value={value} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}

/** A value as the API gives it: arrays, maps and structs come as JSON. */
export function Value({ value }: { value: unknown }) {
  if (value === null || value === undefined) {
    return <span className="text-muted">NULL</span>
  }
  if (typeof value === 'object') {
    return <code>{JSON.stringify(value)}</code>
  }
  return <>{String(value)}</>
}
