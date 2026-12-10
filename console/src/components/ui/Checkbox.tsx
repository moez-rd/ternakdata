import { Checkbox as BaseCheckbox } from '@base-ui/react/checkbox'
import type { ReactNode } from 'react'
import { cn } from '@/lib/cn'
import { Icon } from '@/components/Icon'

/** Styled Base UI checkbox. Renders an inline label wrapper when `children` is provided. */
export function Checkbox({
  checked,
  onCheckedChange,
  disabled,
  'aria-label': ariaLabel,
  className,
  children,
}: {
  checked: boolean
  onCheckedChange: (checked: boolean) => void
  disabled?: boolean
  'aria-label'?: string
  className?: string
  children?: ReactNode
}) {
  const control = (
    <BaseCheckbox.Root
      checked={checked}
      onCheckedChange={onCheckedChange}
      disabled={disabled}
      aria-label={ariaLabel}
      className={cn(
        'inline-flex h-4 w-4 shrink-0 items-center justify-center rounded border border-border-field bg-bg text-accent-text transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-50 data-[checked]:border-accent data-[checked]:bg-accent',
        !children && className,
      )}
    >
      <BaseCheckbox.Indicator className="flex items-center justify-center">
        <Icon name="check" size={12} strokeWidth={2.25} />
      </BaseCheckbox.Indicator>
    </BaseCheckbox.Root>
  )

  if (!children) {
    return control
  }

  return (
    <label
      className={cn(
        'mb-3 flex max-w-none flex-row items-center gap-2 font-medium',
        disabled ? 'cursor-not-allowed opacity-50' : 'cursor-pointer',
        className,
      )}
    >
      {control}
      <span>{children}</span>
    </label>
  )
}
