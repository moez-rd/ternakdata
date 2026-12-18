import { useEffect, useRef, useState, type ChangeEvent } from 'react'
import { abortUpload, uploadFile, UploadCanceled, type VolumeRef } from '@/features/catalogs/api'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { formatBytes } from '@/lib/format'

type UploadState = 'waiting' | 'sending' | 'failed' | 'done' | 'canceled'

type Item = {
  key: number
  name: string
  path: string
  size: number
  state: UploadState
  sent: number
  error: string | null
}

// What the queue needs and the screen does not show.
type Job = { file: File; path: string; uploadId: string | null; controller: AbortController }

/**
 * Uploads files into `folder` of the volume, one at a time, each in parts. A part that
 * fails is tried again; when it keeps failing the file waits, and Resume sends only the
 * parts the control plane has not received. Leaving the page cancels what is left.
 */
export function VolumeUploads({
  volume,
  folder,
  onUploaded,
}: {
  volume: VolumeRef
  folder: string
  onUploaded: () => void
}) {
  const [items, setItems] = useState<Item[]>([])
  const jobs = useRef(new Map<number, Job>())
  const queue = useRef<number[]>([])
  const busy = useRef(false)
  const gone = useRef(false)
  const nextKey = useRef(1)
  const input = useRef<HTMLInputElement>(null)

  const update = (key: number, patch: Partial<Item>) =>
    setItems((list) => list.map((item) => (item.key === key ? { ...item, ...patch } : item)))

  function pump() {
    if (busy.current || gone.current) {
      return
    }
    const key = queue.current.shift()
    const job = key === undefined ? undefined : jobs.current.get(key)
    if (key === undefined || job === undefined) {
      return
    }
    busy.current = true
    job.controller = new AbortController()
    update(key, { state: 'sending', error: null })
    uploadFile({
      ref: volume,
      path: job.path,
      file: job.file,
      uploadId: job.uploadId,
      signal: job.controller.signal,
      onStarted: (uploadId) => {
        job.uploadId = uploadId
      },
      onProgress: (sent) => update(key, { sent }),
    })
      .then(() => {
        jobs.current.delete(key)
        update(key, { state: 'done', sent: job.file.size })
        onUploaded()
      })
      .catch((error: unknown) => {
        if (error instanceof UploadCanceled) {
          // Canceled while starting: the upload may have opened after all.
          dropOnServer(job)
          return
        }
        update(key, {
          state: 'failed',
          error: error instanceof Error ? error.message : String(error),
        })
      })
      .finally(() => {
        busy.current = false
        pump()
      })
  }

  function dropOnServer(job: Job) {
    if (job.uploadId) {
      // Best effort: an upload left open is aborted by the control plane within a day.
      void abortUpload(volume, job.uploadId).catch(() => undefined)
      job.uploadId = null
    }
  }

  function add(event: ChangeEvent<HTMLInputElement>) {
    const files = [...(event.target.files ?? [])]
    event.target.value = ''
    const added = files.map((file): Item => {
      const key = nextKey.current++
      const path = folder + file.name
      jobs.current.set(key, { file, path, uploadId: null, controller: new AbortController() })
      queue.current.push(key)
      return { key, name: file.name, path, size: file.size, state: 'waiting', sent: 0, error: null }
    })
    setItems((list) => [...list, ...added])
    pump()
  }

  function resume(key: number) {
    queue.current.push(key)
    update(key, { state: 'waiting', error: null })
    pump()
  }

  function cancel(key: number) {
    const job = jobs.current.get(key)
    queue.current = queue.current.filter((queued) => queued !== key)
    jobs.current.delete(key)
    update(key, { state: 'canceled', error: null })
    if (job === undefined) {
      return
    }
    job.controller.abort()
    dropOnServer(job)
  }

  const clearFinished = () =>
    setItems((list) => list.filter((item) => item.state !== 'done' && item.state !== 'canceled'))

  const active = items.some((item) => item.state === 'waiting' || item.state === 'sending')

  // Closing the tab mid-upload loses it: the browser asks first.
  useEffect(() => {
    if (!active) {
      return
    }
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [active])

  // Leaving the page cancels the uploads still going.
  useEffect(() => {
    const running = jobs.current
    gone.current = false
    return () => {
      gone.current = true
      for (const job of running.values()) {
        job.controller.abort()
        dropOnServer(job)
      }
    }
    // The volume does not change while this component lives (the page keys it).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return (
    <div className="mb-4">
      <input ref={input} type="file" multiple hidden onChange={add} />
      <div className="flex flex-wrap items-center gap-3">
        <Button type="button" onClick={() => input.current?.click()}>
          <Icon name="upload" />
          Upload files
        </Button>
        <span className="text-sm text-muted">
          Into <code>{folder || '/'}</code>. A file with the same name is replaced.
        </span>
        {items.some((item) => item.state === 'done' || item.state === 'canceled') && (
          <Button type="button" variant="quiet" onClick={clearFinished}>
            Clear finished
          </Button>
        )}
      </div>
      {items.length > 0 && (
        <ul className="mt-3 mb-0 list-none p-0">
          {items.map((item) => (
            <li key={item.key} className="my-2 flex flex-wrap items-center gap-3">
              <Icon name="file" className="text-muted" />
              <span className="min-w-40 truncate" title={item.path}>
                {item.name}
              </span>
              <progress
                className="w-48"
                max={Math.max(item.size, 1)}
                value={item.state === 'done' ? Math.max(item.size, 1) : item.sent}
              />
              <span className="text-sm text-muted">
                {describe(item)}
              </span>
              {item.state === 'failed' && (
                <Button type="button" variant="quiet" onClick={() => resume(item.key)}>
                  <Icon name="refresh" />
                  Resume
                </Button>
              )}
              {(item.state === 'waiting' || item.state === 'sending' || item.state === 'failed') && (
                <Button type="button" variant="quiet" onClick={() => cancel(item.key)}>
                  <Icon name="close" />
                  Cancel
                </Button>
              )}
              {item.error && <span className="w-full text-sm text-danger">{item.error}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function describe(item: Item): string {
  const progress = `${formatBytes(item.sent)} of ${formatBytes(item.size)}`
  switch (item.state) {
    case 'waiting':
      return 'Waiting'
    case 'sending':
      return progress
    case 'failed':
      return `Stopped at ${progress}`
    case 'done':
      return `Uploaded, ${formatBytes(item.size)}`
    case 'canceled':
      return 'Canceled'
  }
}
