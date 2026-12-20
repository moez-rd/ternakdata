import { useEffect, useMemo, useRef, useState } from 'react'
import { FRAME_HEIGHT_MESSAGE, frameDocument, OUTPUT_FRAME_SANDBOX } from '@/features/runs/notebook'

// Tall outputs scroll inside their frame.
const MAX_HEIGHT = 640
const FIRST_HEIGHT = 48

/**
 * An output's HTML, and its scripts, in a frame sandboxed to an origin of its own: it
 * reaches nothing of the console. The frame says how tall its content is, and grows to it.
 */
export function OutputFrame({ html, title }: { html: string; title: string }) {
  const frame = useRef<HTMLIFrameElement>(null)
  const [height, setHeight] = useState(FIRST_HEIGHT)
  const document = useMemo(() => {
    // The frame cannot read the console's colours: it is given them.
    const style = getComputedStyle(window.document.documentElement)
    return frameDocument(html, {
      text: style.getPropertyValue('--text').trim() || 'CanvasText',
      background: style.getPropertyValue('--code-bg').trim() || 'Canvas',
    })
  }, [html])

  useEffect(() => {
    function onMessage(event: MessageEvent) {
      // Only this frame's own messages; a sandboxed frame's origin is "null".
      if (event.source !== frame.current?.contentWindow) {
        return
      }
      const data = event.data as { type?: unknown; height?: unknown } | null
      if (data?.type === FRAME_HEIGHT_MESSAGE && typeof data.height === 'number' && Number.isFinite(data.height)) {
        setHeight(Math.min(MAX_HEIGHT, Math.max(16, Math.ceil(data.height))))
      }
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [])

  return (
    <iframe
      ref={frame}
      title={title}
      sandbox={OUTPUT_FRAME_SANDBOX}
      srcDoc={document}
      referrerPolicy="no-referrer"
      className="block w-full border-0 bg-code-bg"
      style={{ height }}
    />
  )
}
