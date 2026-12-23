import { Autocomplete as BaseAutocomplete } from '@base-ui/react/autocomplete'
import type { ComponentPropsWithoutRef } from 'react'
import { cn } from '@/lib/cn'
import { INPUT_STYLE } from '@/lib/styles'

/**
 * A text input that suggests names while any text can be typed: for something that may not
 * be there yet, such as a table. To pick only from a list, use `Select` or `Combobox`.
 */
export function Autocomplete({
  items,
  value,
  onValueChange,
  disabled,
  className,
  ...input
}: {
  items: readonly string[]
  value: string
  onValueChange: (value: string) => void
} & Pick<
  ComponentPropsWithoutRef<'input'>,
  'aria-label' | 'className' | 'disabled' | 'maxLength' | 'pattern' | 'placeholder' | 'required' | 'title'
>) {
  return (
    <BaseAutocomplete.Root
      items={items}
      value={value}
      onValueChange={onValueChange}
      disabled={disabled}
      openOnInputClick
    >
      <BaseAutocomplete.Input
        autoComplete="off"
        spellCheck={false}
        className={cn(INPUT_STYLE, className)}
        {...input}
      />
      <BaseAutocomplete.Portal>
        <BaseAutocomplete.Positioner sideOffset={8} align="start" className="z-50 outline-none">
          <BaseAutocomplete.Popup className="max-h-[min(18rem,var(--available-height))] w-[var(--anchor-width)] overflow-y-auto overscroll-contain rounded-md border border-border bg-surface py-1 text-text shadow-lg outline-none data-[empty]:hidden">
            <BaseAutocomplete.List>
              {(item: string) => (
                <BaseAutocomplete.Item
                  key={item}
                  value={item}
                  className="cursor-pointer px-3 py-1.5 [overflow-wrap:anywhere] text-text outline-none select-none data-[highlighted]:bg-bg"
                >
                  {item}
                </BaseAutocomplete.Item>
              )}
            </BaseAutocomplete.List>
          </BaseAutocomplete.Popup>
        </BaseAutocomplete.Positioner>
      </BaseAutocomplete.Portal>
    </BaseAutocomplete.Root>
  )
}
