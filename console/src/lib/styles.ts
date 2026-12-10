import { cn } from '@/lib/cn'

export type ButtonVariant = 'primary' | 'quiet' | 'danger' | 'link'

const BUTTON_BASE =
  'inline-flex items-center justify-center gap-1.5 rounded-md font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-50 no-underline hover:no-underline'

const BUTTON_VARIANTS: Record<ButtonVariant, string> = {
  primary: 'bg-accent px-4 py-2 text-accent-text hover:not-disabled:bg-accent-hover',
  quiet: 'border border-border bg-transparent px-3 py-1 text-text hover:not-disabled:bg-bg',
  danger: 'bg-danger px-4 py-2 text-white hover:not-disabled:opacity-90',
  link: 'rounded-none p-0 font-normal text-accent underline hover:underline',
}

/** Class list for button-styled elements, including router `<Link>` actions. */
export function buttonStyles(variant: ButtonVariant = 'primary', className?: string) {
  return cn(BUTTON_BASE, BUTTON_VARIANTS[variant], className)
}

export type BadgeTone = 'ok' | 'warn' | 'fail' | 'neutral'

const BADGE_TONES: Record<BadgeTone, string> = {
  ok: 'bg-ok-bg',
  warn: 'bg-warn-bg',
  fail: 'bg-fail-bg',
  neutral: 'border border-border',
}

/** Shared pill styling for status and state labels. */
export function badgeStyles(tone: BadgeTone, className?: string) {
  return cn(
    'inline-block rounded-full px-2 py-0.5 text-xs font-semibold',
    BADGE_TONES[tone],
    className,
  )
}
