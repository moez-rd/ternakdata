import { Select as BaseSelect } from '@base-ui/react/select'
import { cn } from '@/lib/cn'
import { Icon } from '@/components/Icon'
import type { ControlSize } from '@/lib/styles'

export interface SelectOption<T extends string = string> {
  value: T
  label: string
  /** More about it, muted after its label in the list only, such as a column's type. */
  detail?: string
}

const SIZES: Record<ControlSize, string> = {
  md: 'h-8 min-w-36 gap-2 px-3',
  sm: 'h-6 min-w-24 gap-1 px-2 text-sm',
}

/** The console's only select, a styled Base UI select; there are no native `<select>` elements. */
export function Select<T extends string>({
  value,
  onValueChange,
  options,
  disabled,
  placeholder,
  size = 'md',
  'aria-label': ariaLabel,
  className,
}: {
  value: T
  onValueChange: (value: T) => void
  options: readonly SelectOption<T>[]
  disabled?: boolean
  placeholder?: string
  /** `md` (32px) in forms; `sm` (24px) beside text and in toolbars, like a small button. */
  size?: ControlSize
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
          // Matches a text input (src/index.css): same edge, fill, focus ring and placeholder
          // color, and no hover change. The ring also stays while the list is open, since focus
          // then moves into the list.
          'inline-flex items-center justify-between rounded-md border border-border-field bg-bg text-left font-normal text-text data-[placeholder]:text-muted focus-visible:outline-3 focus-visible:-outline-offset-1 focus-visible:outline-accent data-[popup-open]:outline-3 data-[popup-open]:-outline-offset-1 data-[popup-open]:outline-accent aria-invalid:border-danger disabled:cursor-not-allowed disabled:opacity-50',
          SIZES[size],
          className,
        )}
      >
        <BaseSelect.Value placeholder={placeholder} className="truncate" />
        <BaseSelect.Icon className="flex shrink-0 text-muted">
          <Icon name="chevron-down" />
        </BaseSelect.Icon>
      </BaseSelect.Trigger>
      <BaseSelect.Portal>
        {/* 8px clears the 3px ring the open trigger wears. */}
        <BaseSelect.Positioner sideOffset={8} alignItemWithTrigger={false} className="z-50 outline-none">
          <BaseSelect.Popup className="max-h-72 min-w-[var(--anchor-width)] overflow-y-auto rounded-md border border-border bg-surface py-1 text-text shadow-lg outline-none">
            <BaseSelect.List>
              {options.map((option) => (
                // Items run edge to edge; the chosen one is told by its accent fill alone.
                <BaseSelect.Item
                  key={option.value}
                  value={option.value}
                  className={cn(
                    'flex cursor-pointer items-center px-3 py-1.5 text-text outline-none select-none data-[highlighted]:bg-bg data-[selected]:bg-accent data-[selected]:text-accent-text data-[selected]:data-[highlighted]:bg-accent-hover',
                    // The same text size as the trigger, which matches a text input.
                    size === 'sm' && 'text-sm',
                  )}
                >
                  <BaseSelect.ItemText>{option.label}</BaseSelect.ItemText>
                  {option.detail && <span className="ml-2 text-sm opacity-70">{option.detail}</span>}
                </BaseSelect.Item>
              ))}
            </BaseSelect.List>
          </BaseSelect.Popup>
        </BaseSelect.Positioner>
      </BaseSelect.Portal>
    </BaseSelect.Root>
  )
}
