import type { HTMLAttributes, ReactNode } from 'react'
import { Icon, type IconName } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/cn'

/** info: worth knowing or a step to take first; ok: done; warn: needs a look; fail: went wrong. */
export type BannerTone = 'info' | 'ok' | 'warn' | 'fail'

const TONES: Record<BannerTone, { box: string; icon: IconName; mark: string }> = {
  info: { box: 'bg-info-bg', icon: 'info', mark: 'text-info' },
  ok: { box: 'bg-ok-bg', icon: 'success', mark: 'text-ok' },
  warn: { box: 'bg-warn-bg', icon: 'warning', mark: 'text-warn' },
  fail: { box: 'bg-fail-bg', icon: 'error', mark: 'text-fail' },
}

/**
 * A message about the page, in context: a tinted box with the tone's icon, an optional bold
 * title, and the message in `text`. With `onDismiss` it has a close button. Give `role="alert"`
 * to a failure the person just caused, `role="status"` to one that appears on its own.
 */
export function Banner({
  tone,
  title,
  onDismiss,
  className,
  children,
  ...props
}: HTMLAttributes<HTMLDivElement> & {
  tone: BannerTone
  title?: ReactNode
  onDismiss?: () => void
  children?: ReactNode
}) {
  const { box, icon, mark } = TONES[tone]
  return (
    <div className={cn('mb-4 flex items-start gap-2.5 rounded-md p-4', box, className)} {...props}>
      <Icon name={icon} className={cn('mt-[3px]', mark)} />
      <div className="inline-links min-w-0 flex-1">
        {title && <p className="mb-1 font-semibold">{title}</p>}
        {children}
      </div>
      {onDismiss && (
        <Button
          type="button"
          variant="quiet"
          size="sm"
          iconOnly
          aria-label="Dismiss"
          className="-my-0.5 -mr-1 border-transparent"
          onClick={onDismiss}
        >
          <Icon name="close" />
        </Button>
      )}
    </div>
  )
}
