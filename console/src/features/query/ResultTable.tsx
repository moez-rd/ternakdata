import type { ReactNode } from 'react'
import type { QueryResult } from '@/api/client'
import { Card } from '@/components/ui/Card'
import { DataGrid } from '@/components/ui/DataGrid'

/** The rows of an endpoint call, in a card. `whenTruncated` says how to get the rest. */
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
      <DataGrid
        columns={result.columns}
        rows={result.rows}
        label="Rows of the call"
        className="max-h-[60vh] rounded-md border border-grid"
      />
    </Card>
  )
}
