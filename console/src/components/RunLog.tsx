import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import type { Run } from '../api/client'
import { isActive, runLogQuery, type RunTarget } from '../api/runs'
import { formatDateTime } from '../lib/format'
import { ErrorMessage } from './ErrorMessage'

/** What the runner of a run wrote, as it writes it. Keeps the newest lines in view,
 * unless the reader has scrolled up. */
export function RunLog({ target, run }: { target: RunTarget; run: Run }) {
  const queryClient = useQueryClient()
  const log = useQuery(runLogQuery(queryClient, target, run))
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
      <h3 className="wrap">Log of the run of {formatDateTime(run.started_at ?? run.created_at)}</h3>
      <ErrorMessage error={log.error} />
      <pre className="log" ref={box} onScroll={onScroll}>
        {log.isPending ? 'Loading…' : text || <span className="muted">{empty}</span>}
      </pre>
    </>
  )
}
