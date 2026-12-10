import { Separator as BaseSeparator } from '@base-ui/react/separator'
import type { ComponentPropsWithoutRef } from 'react'
import { cn } from '@/lib/cn'

export function Separator({
  orientation = 'horizontal',
  className,
  ...props
}: ComponentPropsWithoutRef<typeof BaseSeparator>) {
  return (
    <BaseSeparator
      orientation={orientation}
      className={cn(
        'shrink-0 bg-border',
        orientation === 'horizontal' ? 'h-px w-full' : 'h-full w-px',
        className,
      )}
      {...props}
    />
  )
}
