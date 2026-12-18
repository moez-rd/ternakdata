import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import type { Run } from '@/api/client'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { isActive, runLogQuery } from '@/features/runs/api'
import { runName } from '@/features/runs/runs'
import { formatDateTime } from '@/lib/format'
import { cn } from '@/lib/cn'

/** What the runner of a run wrote, as it writes it. Keeps the newest lines in view,
 * unless the reader has scrolled up. Download log saves what is read so far. On the run's
 * own page (`page`) it has no heading of its own and takes more of the height. */
export function RunLog({ project, run, page = false }: { project: string; run: Run; page?: boolean }) {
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
      following.current = element.scrollHeight - element.scrollTop - element.clientHeight < 24
    }
  }

  function download() {
    const url = URL.createObjectURL(new Blob([text], { type: 'text/plain' }))
    const link = document.createElement('a')
    link.href = url
    link.download = `run-${runName(run)}.log`
    link.click()
    URL.revokeObjectURL(url)
  }

  let empty = 'Nothing was logged.'
  if (run.status === 'queued') {
    empty = 'Waiting for the orchestrator to start the run…'
  } else if (isActive(run)) {
    empty = 'Waiting for the runner to write…'
  }

  return (
    <>
      <div className="mb-2 flex flex-wrap items-center justify-between gap-3">
        {page ? (
          <span className="text-sm text-muted">
            {isActive(run) ? 'Follows the log while the run goes on.' : 'The whole log of the run.'}
          </span>
        ) : (
          <h3 className="m-0 wrap-anywhere">Log of the run of {formatDateTime(run.started_at ?? run.created_at)}</h3>
        )}
        <Button type="button" variant="quiet" size="sm" disabled={!text} onClick={download}>
          <Icon name="download" />
          Download log
        </Button>
      </div>
      <ErrorMessage error={log.error} />
      <pre
        className={cn(
          'mb-4 overflow-auto rounded-md border border-border bg-bg p-3 text-xs leading-relaxed whitespace-pre-wrap wrap-anywhere',
          page ? 'h-[calc(100dvh-20rem)] min-h-64' : 'max-h-[50vh]',
        )}
        ref={box}
        tabIndex={0}
        aria-label="Run log"
        onScroll={onScroll}
      >
        {log.isPending ? 'Loading…' : text || <span className="text-muted">{empty}</span>}
      </pre>
    </>
  )
}
