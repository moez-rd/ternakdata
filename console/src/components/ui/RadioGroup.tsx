import { Radio } from '@base-ui/react/radio'
import { RadioGroup as BaseRadioGroup } from '@base-ui/react/radio-group'
import type { ReactNode } from 'react'
import { cn } from '@/lib/cn'

export function RadioGroup<T extends string>({
  value,
  onValueChange,
  disabled,
  className,
  children,
}: {
  value: T
  onValueChange: (value: T) => void
  disabled?: boolean
  className?: string
  children: ReactNode
}) {
  return (
    <BaseRadioGroup
      value={value}
      disabled={disabled}
      onValueChange={(next) => {
        if (typeof next === 'string') {
          onValueChange(next as T)
        }
      }}
      className={cn('flex flex-col gap-2', className)}
    >
      {children}
    </BaseRadioGroup>
  )
}

export function RadioItem({
  value,
  disabled,
  className,
  children,
}: {
  value: string
  disabled?: boolean
  className?: string
  children: ReactNode
}) {
  return (
    <label
      className={cn(
        'mb-0 flex max-w-none flex-row items-center gap-2 font-medium',
        disabled ? 'cursor-not-allowed opacity-50' : 'cursor-pointer',
        className,
      )}
    >
      <Radio.Root
        value={value}
        disabled={disabled}
        // Checked is a thick accent ring around the page color, with no dot inside.
        className="inline-flex h-4 w-4 shrink-0 rounded-full border border-border-field bg-bg transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-50 data-[checked]:border-[5px] data-[checked]:border-accent"
      />
      <span>{children}</span>
    </label>
  )
}
