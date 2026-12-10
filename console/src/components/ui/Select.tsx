import { Select as BaseSelect } from '@base-ui/react/select'
import { cn } from '@/lib/cn'
import { Icon } from '@/components/Icon'

export interface SelectOption<T extends string = string> {
  value: T
  label: string
}

/** Styled Base UI select replacing native `<select>` elements across the console. */
export function Select<T extends string>({
  value,
  onValueChange,
  options,
  disabled,
  placeholder,
  'aria-label': ariaLabel,
  className,
}: {
  value: T
  onValueChange: (value: T) => void
  options: readonly SelectOption<T>[]
  disabled?: boolean
  placeholder?: string
  'aria-label'?: string
  className?: string
}) {
  const items = Object.fromEntries(options.map((option) => [option.value, option.label]))

  return (
    <BaseSelect.Root
      value={value}
      disabled={disabled}
      items={items}
      onValueChange={(next) => {
        if (next !== null) {
          onValueChange(next as T)
        }
      }}
    >
      <BaseSelect.Trigger
        aria-label={ariaLabel}
        className={cn(
          'inline-flex min-w-36 items-center justify-between gap-2 rounded-md border border-border-field bg-bg px-2.5 py-2 text-left font-normal text-text transition-colors hover:not-disabled:border-accent focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-50',
          className,
        )}
      >
        <BaseSelect.Value placeholder={placeholder} className="truncate" />
        <BaseSelect.Icon className="flex shrink-0 text-muted">
          <Icon name="chevron-down" />
        </BaseSelect.Icon>
      </BaseSelect.Trigger>
      <BaseSelect.Portal>
        <BaseSelect.Positioner sideOffset={4} alignItemWithTrigger={false} className="z-50 outline-none">
          <BaseSelect.Popup className="max-h-72 min-w-[var(--anchor-width)] overflow-y-auto rounded-md border border-border bg-surface p-1 text-text shadow-lg outline-none">
            <BaseSelect.List>
              {options.map((option) => (
                <BaseSelect.Item
                  key={option.value}
                  value={option.value}
                  className="flex cursor-pointer items-center justify-between gap-2 rounded px-2.5 py-1.5 text-sm text-text outline-none select-none data-[highlighted]:bg-bg data-[selected]:font-semibold"
                >
                  <BaseSelect.ItemText>{option.label}</BaseSelect.ItemText>
                  <BaseSelect.ItemIndicator className="flex shrink-0 text-accent">
                    <Icon name="check" />
                  </BaseSelect.ItemIndicator>
                </BaseSelect.Item>
              ))}
            </BaseSelect.List>
          </BaseSelect.Popup>
        </BaseSelect.Positioner>
      </BaseSelect.Portal>
    </BaseSelect.Root>
  )
}
