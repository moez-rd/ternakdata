import type { HTMLAttributes } from 'react'
import { cn } from '@/lib/cn'

/** ok: done well; info: in progress; warn: needs a look; fail: went wrong; neutral: waiting or not running. */
export type BadgeTone = 'ok' | 'info' | 'warn' | 'fail' | 'neutral'

const TONES: Record<BadgeTone, string> = {
  ok: 'bg-ok-bg text-ok',
  info: 'bg-info-bg text-info',
  warn: 'bg-warn-bg text-warn',
  fail: 'bg-fail-bg text-fail',
  neutral: 'bg-neutral-bg text-neutral',
}

/** A tinted 20px tag for a state, in its own lowercase word. For a run or resource status, use `StatusBadge`. */
export function Badge({
  tone = 'neutral',
  className,
  ...props
}: HTMLAttributes<HTMLSpanElement> & { tone?: BadgeTone }) {
  return (
    <span
      className={cn(
        'inline-flex h-5 items-center gap-1 rounded-sm px-2 text-xs font-medium whitespace-nowrap',
        TONES[tone],
        className,
      )}
      {...props}
    />
  )
}
