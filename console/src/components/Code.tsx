import { useMemo } from 'react'
import { highlight } from '@/lib/highlight'

/** Code to read, in the editor's colors. Put it in a `pre` or `code`. */
export function Code({ children, language }: { children: string; language?: string | null }) {
  const spans = useMemo(() => highlight(children, language), [children, language])
  return spans.map((span, index) =>
    span.className ? (
      <span key={index} className={span.className}>
        {span.text}
      </span>
    ) : (
      span.text
    ),
  )
}
