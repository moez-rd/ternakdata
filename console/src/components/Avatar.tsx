import { useState } from 'react'
import { cn } from '@/lib/cn'

const SIZES = {
  sm: 'size-6 text-xs',
  md: 'size-7 text-xs',
} as const

/** A person's picture from the IdP, falling back to their initial when absent or broken. */
export function Avatar({
  name,
  picture,
  size = 'md',
  muted = false,
  className,
}: {
  name: string
  picture?: string | null
  size?: keyof typeof SIZES
  muted?: boolean
  className?: string
}) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null)
  const initial = name.trim().charAt(0) || '?'

  if (picture && failedUrl !== picture) {
    return (
      <img
        src={picture}
        alt=""
        aria-hidden="true"
        referrerPolicy="no-referrer"
        onError={() => setFailedUrl(picture)}
        className={cn('shrink-0 rounded-full object-cover', SIZES[size], className)}
      />
    )
  }

  return (
    <span
      aria-hidden="true"
      className={cn(
        'grid shrink-0 place-items-center rounded-full font-semibold uppercase',
        muted ? 'bg-neutral-bg text-neutral' : 'bg-accent text-accent-text',
        SIZES[size],
        className,
      )}
    >
      {initial}
    </span>
  )
}
