import { Combobox as BaseCombobox } from '@base-ui/react/combobox'
import { useState, type ReactNode } from 'react'
import { Icon } from '@/components/Icon'
import { cn } from '@/lib/cn'

/**
 * A button that opens a filterable list, a Base UI combobox with its input inside the popup.
 * For picking one item from a list too long for a menu, such as the project selector.
 */
export function Combobox<T>({
  items,
  value,
  onValueChange,
  itemToLabel,
  itemKey,
  renderItem,
  trigger,
  triggerLabel,
  triggerClassName,
  filterLabel,
  empty,
  footer,
  side = 'bottom',
}: {
  items: readonly T[]
  value: T | null
  onValueChange: (value: T) => void
  /** The text the filter matches and the input shows. */
  itemToLabel: (item: T) => string
  itemKey: (item: T) => string
  /** An item's row; the label alone when left out. */
  renderItem?: (item: T) => ReactNode
  /** What the button shows. */
  trigger: ReactNode
  /** The button's accessible name, with the current value: a combobox does not take its name from its content. */
  triggerLabel: string
  triggerClassName?: string
  /** The filter input's accessible name and placeholder. */
  filterLabel: string
  /** Shown when the filter matches nothing. */
  empty: string
  /** Links under the list, such as "All projects". Gets `close` to call when one is used. */
  footer?: (close: () => void) => ReactNode
  side?: 'bottom' | 'right'
}) {
  const [open, setOpen] = useState(false)

  return (
    <BaseCombobox.Root
      items={items as T[]}
      value={value}
      onValueChange={(next) => {
        if (next !== null) {
          onValueChange(next as T)
        }
      }}
      itemToStringLabel={itemToLabel}
      isItemEqualToValue={(a, b) => itemKey(a) === itemKey(b)}
      open={open}
      onOpenChange={setOpen}
    >
      <BaseCombobox.Trigger
        aria-label={triggerLabel}
        className={cn(
          'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent',
          triggerClassName,
        )}
      >
        {trigger}
      </BaseCombobox.Trigger>
      <BaseCombobox.Portal>
        <BaseCombobox.Positioner side={side} align="start" sideOffset={4} className="z-50 outline-none">
          <BaseCombobox.Popup
            aria-label={filterLabel}
            className="flex max-h-[min(24rem,var(--available-height))] w-72 max-w-[var(--available-width)] flex-col overflow-hidden rounded-md border border-border bg-surface text-text shadow-lg outline-none"
          >
            <div className="border-b border-border p-2">
              <BaseCombobox.Input
                placeholder={filterLabel}
                aria-label={filterLabel}
                className="h-8 w-full rounded-md border border-border-field bg-bg px-3 text-sm text-text placeholder:text-muted focus:outline-3 focus:-outline-offset-1 focus:outline-accent"
              />
            </div>
            <BaseCombobox.Empty className="px-3 py-2 text-sm text-muted empty:hidden">
              {empty}
            </BaseCombobox.Empty>
            <BaseCombobox.List className="min-h-0 flex-1 overflow-y-auto overscroll-contain py-1 empty:hidden">
              {(item: T) => (
                <BaseCombobox.Item
                  key={itemKey(item)}
                  value={item}
                  className="flex cursor-pointer items-center gap-2 px-3 py-1.5 text-sm text-text outline-none select-none data-[highlighted]:bg-bg data-[selected]:font-semibold"
                >
                  <span className="min-w-0 flex-1">{renderItem ? renderItem(item) : itemToLabel(item)}</span>
                  <BaseCombobox.ItemIndicator className="flex text-accent">
                    <Icon name="check" />
                  </BaseCombobox.ItemIndicator>
                </BaseCombobox.Item>
              )}
            </BaseCombobox.List>
            {footer && (
              <div className="flex flex-col border-t border-border py-1">{footer(() => setOpen(false))}</div>
            )}
          </BaseCombobox.Popup>
        </BaseCombobox.Positioner>
      </BaseCombobox.Portal>
    </BaseCombobox.Root>
  )
}

/** The class of a link in a combobox's footer, styled like a list item. */
export const COMBOBOX_FOOTER_ITEM =
  'flex items-center gap-2 px-3 py-1.5 text-sm text-text no-underline outline-none hover:bg-bg hover:no-underline focus-visible:bg-bg focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent [&_svg]:text-muted'
