import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef } from 'react'
import type { Run } from '@/api/client'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { isActive, runLogQuery } from '@/features/runs/api'
import { runName } from '@/features/runs/runs'
import { cn } from '@/lib/cn'
import { formatDateTime } from '@/lib/format'

type LogTone = 'plain' | 'info' | 'ok' | 'warn' | 'error' | 'debug'

interface ParsedLogLine {
  tone: LogTone
  timestamp?: string
  level?: string
  logger?: string
  message: string
}

// Python runners (dlt_runner / dbt_runner): `2026-12-19 12:34:56,789 INFO dlt_runner message`
const PYTHON_LOG =
  /^(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}(?:[.,]\d+)?)\s+(DEBUG|INFO|WARN|WARNING|ERROR|CRITICAL)\s+(\S+)\s*(.*)$/
// Spark JVM: `26/12/19 12:34:56 INFO IcebergCatalog: message`
const SPARK_LOG =
  /^(\d{2}\/\d{2}\/\d{2}\s+\d{2}:\d{2}:\d{2})\s+(DEBUG|INFO|WARN|ERROR|FATAL)\s+([^:]+:)\s*(.*)$/
// dbt CLI (`--no-use-colors`): `12:34:56  1 of 5 OK created sql table ...`
const DBT_LOG = /^(\d{2}:\d{2}:\d{2})\s{1,2}(.*)$/

function toneForLevel(level: string): LogTone {
  switch (level) {
    case 'DEBUG':
      return 'debug'
    case 'INFO':
      return 'info'
    case 'WARN':
    case 'WARNING':
      return 'warn'
    case 'ERROR':
    case 'CRITICAL':
    case 'FATAL':
      return 'error'
    default:
      return 'plain'
  }
}

function classifyText(text: string, { dbt = false } = {}): LogTone {
  if (dbt) {
    if (/\b(ERROR|FAIL)\b/.test(text) || /Completed with [1-9]\d* error/.test(text)) {
      return 'error'
    }
    if (/\bWARN(ING)?\b/.test(text)) {
      return 'warn'
    }
    if (/\b(OK|PASS)\b/.test(text) || /Completed successfully/.test(text)) {
      return 'ok'
    }
    return 'plain'
  }
  if (/Traceback|\b\w*(Error|Exception):/.test(text)) {
    return 'error'
  }
  if (/^\s*\w*Warning:/.test(text)) {
    return 'warn'
  }
  return 'plain'
}

function parseLine(line: string): ParsedLogLine {
  const python = PYTHON_LOG.exec(line)
  if (python) {
    const [, timestamp, level, logger, message] = python
    return { tone: toneForLevel(level), timestamp, level, logger, message }
  }
  const spark = SPARK_LOG.exec(line)
  if (spark) {
    const [, timestamp, level, logger, message] = spark
    return { tone: toneForLevel(level), timestamp, level, logger, message }
  }
  const dbt = DBT_LOG.exec(line)
  if (dbt) {
    const [, timestamp, message] = dbt
    return { tone: classifyText(message, { dbt: true }), timestamp, message }
  }
  return { tone: classifyText(line), message: line }
}

const ROW_TONE: Record<LogTone, string> = {
  plain: '',
  debug: '',
  info: '',
  ok: '',
  warn: 'bg-warn-bg/50',
  error: 'bg-fail-bg/50',
}

const LEVEL_TONE: Record<LogTone, string> = {
  plain: 'text-muted',
  debug: 'text-muted',
  info: 'text-info font-semibold',
  ok: 'text-ok font-semibold',
  warn: 'text-warn font-semibold',
  error: 'text-fail font-semibold',
}

const MESSAGE_TONE: Record<LogTone, string> = {
  plain: 'text-text',
  debug: 'text-muted',
  info: 'text-text',
  ok: 'text-ok',
  warn: 'text-warn',
  error: 'text-fail',
}

/** What the runner of a run wrote, as it writes it. Keeps the newest lines in view,
 * unless the reader has scrolled up. Download log saves what is read so far. On the run's
 * own page (`page`) it has no heading of its own and takes more of the height. */
export function RunLog({ project, run, page = false }: { project: string; run: Run; page?: boolean }) {
  const queryClient = useQueryClient()
  const log = useQuery(runLogQuery(queryClient, project, run))
  const box = useRef<HTMLDivElement>(null)
  // Whether the reader is at the bottom: then new lines scroll into view.
  const following = useRef(true)
  const text = log.data?.text ?? ''
  const lines = useMemo(
    () => (text ? text.replace(/\n$/, '').split('\n').map(parseLine) : []),
    [text],
  )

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
      <div
        role="log"
        aria-label="Run log"
        tabIndex={0}
        ref={box}
        onScroll={onScroll}
        className={cn(
          'mb-4 overflow-auto rounded-md border border-border bg-code-bg font-mono text-xs leading-relaxed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent',
          page ? 'h-[calc(100dvh-20rem)] min-h-64' : 'max-h-[50vh]',
        )}
      >
        {log.isPending ? (
          <p className="m-0 px-3 py-3 text-muted">Loading…</p>
        ) : lines.length === 0 ? (
          <p className="m-0 px-3 py-3 text-muted">{empty}</p>
        ) : (
          <div className="py-1.5">
            {lines.map((entry, index) => (
              <div
                key={index}
                className={cn('flex px-3 py-px hover:bg-hover/60', ROW_TONE[entry.tone])}
              >
                <span
                  aria-hidden="true"
                  className="w-10 shrink-0 pr-3 text-right text-muted/60 tabular-nums select-none"
                >
                  {index + 1}
                </span>
                <span className="min-w-0 flex-1 whitespace-pre-wrap wrap-anywhere">
                  {entry.timestamp && <span className="mr-2 text-muted">{entry.timestamp}</span>}
                  {entry.level && (
                    <span className={cn('mr-2', LEVEL_TONE[entry.tone])}>{entry.level}</span>
                  )}
                  {entry.logger && <span className="mr-2 text-muted">{entry.logger}</span>}
                  <span className={MESSAGE_TONE[entry.tone]}>{entry.message}</span>
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </>
  )
}
