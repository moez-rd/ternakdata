import { Collapsible as BaseCollapsible } from '@base-ui/react/collapsible'
import type { ComponentPropsWithoutRef } from 'react'
import { cn } from '@/lib/cn'

export const Collapsible = BaseCollapsible.Root

export function CollapsibleTrigger({
  className,
  ...props
}: ComponentPropsWithoutRef<typeof BaseCollapsible.Trigger>) {
  return (
    <BaseCollapsible.Trigger
      className={cn(
        'inline-flex items-center gap-1.5 border-0 bg-transparent p-0 font-inherit text-inherit focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent',
        className,
      )}
      {...props}
    />
  )
}

export function CollapsiblePanel({
  className,
  ...props
}: ComponentPropsWithoutRef<typeof BaseCollapsible.Panel>) {
  return <BaseCollapsible.Panel className={cn('overflow-hidden', className)} {...props} />
}
