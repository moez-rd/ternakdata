import type { HTMLAttributes, ReactNode } from 'react'
import { cn } from '@/lib/cn'
import { Icon, type IconName } from '@/components/Icon'

/** Highlighted warning or informational banner, with an optional leading sharp icon. */
export function Notice({
  icon,
  className,
  children,
  ...props
}: HTMLAttributes<HTMLDivElement> & {
  icon?: IconName
  children: ReactNode
}) {
  return (
    <div
      className={cn(
        'mb-4 rounded-md bg-warn-bg p-4',
        icon && 'flex items-start gap-2.5',
        className,
      )}
      {...props}
    >
      {icon && <Icon name={icon} className="mt-0.5" />}
      {icon ? <div className="min-w-0 flex-1">{children}</div> : children}
    </div>
  )
}
