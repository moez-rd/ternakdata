import type { ComponentPropsWithoutRef, ElementType, ReactNode } from 'react'
import { cn } from '../lib/cn'

export type CardTone = 'default' | 'danger'

export function Card<T extends ElementType = 'section'>({
  as,
  tone = 'default',
  className,
  children,
  ...props
}: {
  as?: T
  tone?: CardTone
  className?: string
  children?: ReactNode
} & Omit<ComponentPropsWithoutRef<T>, 'as' | 'className' | 'children'>) {
  const Component = as ?? 'section'
  return (
    <Component
      className={cn(
        'mt-6 rounded-lg border bg-surface p-5',
        tone === 'danger' ? 'border-danger' : 'border-border',
        className,
      )}
      {...props}
    >
      {children}
    </Component>
  )
}
