import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import type { Run } from '@/api/client'
import { isActive, runLogQuery } from '@/features/runs/api'
import { formatDateTime } from '@/lib/format'
import { ErrorMessage } from '@/components/ErrorMessage'

/** What the runner of a run wrote, as it writes it. Keeps the newest lines in view,
 * unless the reader has scrolled up. */
export function RunLog({ project, run }: { project: string; run: Run }) {
  const queryClient = useQueryClient()
  const log = useQuery(runLogQuery(queryClient, project, run))
  const box = useRef<HTMLPreElement>(null)
  // Whether the reader is at the bottom: then new lines scroll into view.
  const following = useRef(true)
  const text = log.data?.text ?? ''

  useEffect(() => {
    const element = box.current
    if (element && following.current) {
      element.scrollTop = element.scrollHeight
    }
  }, [text])

  function onScroll() {
    const element = box.current
    if (element) {
      following.current =
        element.scrollHeight - element.scrollTop - element.clientHeight < 24
    }
  }

  let empty = 'Nothing was logged.'
  if (run.status === 'queued') {
    empty = 'Waiting for the orchestrator to start the run…'
  } else if (isActive(run)) {
    empty = 'Waiting for the runner to write…'
  }

  return (
    <>
      <h3 className="wrap-anywhere">Log of the run of {formatDateTime(run.started_at ?? run.created_at)}</h3>
      <ErrorMessage error={log.error} />
      <pre
        className="mb-4 max-h-[50vh] overflow-auto rounded-md border border-border bg-bg p-3 text-xs leading-relaxed whitespace-pre-wrap wrap-anywhere"
        ref={box}
        onScroll={onScroll}
      >
        {log.isPending ? 'Loading…' : text || <span className="text-muted">{empty}</span>}
      </pre>
    </>
  )
}
