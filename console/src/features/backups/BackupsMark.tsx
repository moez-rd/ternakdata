import { Icon } from '@/components/Icon'
import type { WarningTone } from '@/features/backups/backups'
import { cn } from '@/lib/cn'

/** Beside "Backups" in the sidebar and the account menu while there is a warning. */
export function BackupsMark({ tone }: { tone: WarningTone }) {
  return (
    <span className="ml-auto inline-flex">
      <Icon
        name={tone === 'fail' ? 'error' : 'warning'}
        strokeWidth={2}
        className={tone === 'fail' ? 'text-fail!' : 'text-warn!'}
      />
      <span className="sr-only">, needs attention</span>
    </span>
  )
}

/** The same on an icon, in a `relative` parent whose name says it in words. */
export function BackupsDot({ tone }: { tone: WarningTone }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        'absolute -top-0.5 -right-0.5 size-2.5 rounded-full border-2 border-bg',
        tone === 'fail' ? 'bg-fail' : 'bg-warn',
      )}
    />
  )
}
