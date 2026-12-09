import type { ReactNode } from 'react'
import type { QueryResult } from '../api/client'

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
    <section className="card">
      <p className="muted result-summary">
        {result.truncated ? (
          <>
            The first {count.toLocaleString()} rows; there are more. {whenTruncated}
          </>
        ) : (
          `${count.toLocaleString()} ${count === 1 ? 'row' : 'rows'}`
        )}
      </p>
      {count > 0 && (
        <div className="result">
          <table>
            <thead>
              <tr>
                {result.columns.map((column, index) => (
                  <th key={index}>
                    {column.name} <small className="type">{column.type}</small>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {result.rows.map((row, rowIndex) => (
                <tr key={rowIndex}>
                  {row.map((value, index) => (
                    <td key={index}>
                      <Value value={value} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

/** A value as the API gives it: arrays, maps and structs come as JSON. */
function Value({ value }: { value: unknown }) {
  if (value === null || value === undefined) {
    return <span className="muted">NULL</span>
  }
  if (typeof value === 'object') {
    return <code>{JSON.stringify(value)}</code>
  }
  return <>{String(value)}</>
}
