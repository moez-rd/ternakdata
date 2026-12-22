import { Link } from '@tanstack/react-router'
import type { ReactNode } from 'react'
import type { Run } from '@/api/client'
import { ErrorMessage } from '@/components/ErrorMessage'
import { EmptyState } from '@/components/ui/EmptyState'
import {
  Table,
  TableBody,
  TableCell,
  TableColumnHeader,
  TableHead,
  TableRow,
  TableRowHeader,
} from '@/components/ui/Table'
import { hiddenInList } from '@/features/runs/details'
import { RunStartedBy } from '@/features/runs/RunLinks'
import { RunStatusCell } from '@/features/runs/RunStatusCell'
import {
  describeParameters,
  filesSummary,
  ingestionResult,
  nodeSummary,
  runDuration,
  runName,
  transformationResult,
} from '@/features/runs/runs'
import { formatDateTime } from '@/lib/format'

export type TargetRunsKind = 'ingestion' | 'transformation' | 'job'

const RESULT_HEADER: Record<TargetRunsKind, string> = {
  // Rows of each table, or for files how many were copied.
  ingestion: 'Result',
  transformation: 'Nodes',
  job: 'Result',
}

/**
 * Latest runs of an ingestion, transformation or job, linking each run to its own page (TD-39).
 */
export function TargetRunsTable({
  project,
  kind,
  runs,
  isPending,
  error,
  onCancel,
  cancelling,
  cancelError,
}: {
  project: string
  kind: TargetRunsKind
  runs: Run[] | undefined
  isPending: boolean
  error: unknown
  onCancel: (runId: string) => void
  cancelling: boolean
  cancelError: unknown
}) {
  return (
    <>
      <ErrorMessage error={error ?? cancelError} />
      {isPending && !runs ? (
        <p className="m-0 text-muted">Loading…</p>
      ) : runs && runs.length === 0 ? (
        <EmptyState title="No runs yet">
          {kind === 'job'
            ? 'Click Run to start one, or wait for a trigger. The latest 20 runs show here.'
            : 'Click Run to start one. The latest 20 runs show here.'}
        </EmptyState>
      ) : (
        runs && (
          <>
            <Table className="min-w-[44rem]">
              <TableHead>
                <TableRow>
                  <TableColumnHeader>Run</TableColumnHeader>
                  <TableColumnHeader>Status</TableColumnHeader>
                  <TableColumnHeader>Started</TableColumnHeader>
                  <TableColumnHeader>Duration</TableColumnHeader>
                  <TableColumnHeader>{RESULT_HEADER[kind]}</TableColumnHeader>
                  <TableColumnHeader>Started by</TableColumnHeader>
                </TableRow>
              </TableHead>
              <TableBody>
                {runs.map((run) => {
                  const waitsUntil =
                    run.status === 'queued' && run.not_before && run.not_before > run.created_at
                      ? run.not_before
                      : null
                  const params = describeParameters(run.parameters)
                  return (
                    <TableRow key={run.id}>
                      <TableRowHeader className="tabular-nums">
                        <Link to="/p/$project/runs/$run" params={{ project, run: run.id }}>
                          {runName(run)}
                        </Link>
                      </TableRowHeader>
                      <TableCell>
                        <RunStatusCell run={run} onCancel={onCancel} cancelling={cancelling} />
                      </TableCell>
                      <TableCell>
                        <span className="whitespace-nowrap tabular-nums">
                          {run.started_at ? formatDateTime(run.started_at) : <span className="text-muted">-</span>}
                        </span>
                        {waitsUntil && (
                          <span className="block text-xs text-muted">
                            waits until {formatDateTime(waitsUntil)}
                          </span>
                        )}
                      </TableCell>
                      <TableCell>
                        <span className="whitespace-nowrap tabular-nums">
                          {runDuration(run) || <span className="text-muted">-</span>}
                        </span>
                      </TableCell>
                      <TableCell>
                        <RunResultCell run={run} />
                      </TableCell>
                      <TableCell>
                        <RunStartedBy project={project} run={run} />
                        {params && <span className="text-muted"> · {params}</span>}
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
            <p className="m-0 text-sm text-muted">The latest 20 runs.</p>
            {hiddenInList(runs).map((reason) => (
              <p key={reason} className="m-0 text-sm text-muted">
                {reason}
              </p>
            ))}
          </>
        )
      )}
    </>
  )
}

function RunResultCell({ run }: { run: Run }) {
  const ing = ingestionResult(run)
  const tr = transformationResult(run)
  const nodes = nodeSummary(run)
  const files = filesSummary(run)

  const parts: ReactNode[] = []
  if (files) {
    parts.push(<span key="files">{files}</span>)
  }
  if (ing && ing.tables.length > 0) {
    parts.push(
      <span key="tables">
        {ing.tables.map((t) => `${t.name} ${t.rows.toLocaleString()}`).join(', ')}
      </span>,
    )
  }
  if (tr || run.code_version !== null) {
    const commit = tr?.commit
    if (commit || run.code_version !== null || nodes) {
      parts.push(
        <span key="nodes" className="inline-flex flex-wrap items-center gap-1.5">
          {commit && <code>{commit.slice(0, 7)}</code>}
          {run.code_version !== null && (
            <code title={`Version ${run.code_version} of the code`}>v{run.code_version}</code>
          )}
          {nodes && <span>{nodes}</span>}
        </span>,
      )
    }
  }
  if (run.error) {
    parts.push(
      <span key="error" className="block text-danger">
        {run.error}
      </span>,
    )
  }

  if (!run.details_visible) {
    parts.push(
      <span key="hidden" className="block text-muted">
        Details hidden
      </span>,
    )
  }

  if (parts.length === 0) {
    return <span className="text-muted">-</span>
  }
  return <>{parts}</>
}
