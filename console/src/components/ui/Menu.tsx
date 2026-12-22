import { Menu as BaseMenu } from '@base-ui/react/menu'
import type { ComponentPropsWithoutRef } from 'react'
import { cn } from '@/lib/cn'

export const Menu = BaseMenu.Root
export const MenuTrigger = BaseMenu.Trigger
export const MenuRadioGroup = BaseMenu.RadioGroup

export function MenuContent({
  className,
  children,
  align = 'start',
  side = 'bottom',
  sideOffset = 4,
  ...props
}: ComponentPropsWithoutRef<typeof BaseMenu.Popup> & {
  align?: 'start' | 'center' | 'end'
  side?: 'top' | 'bottom' | 'left' | 'right'
  sideOffset?: number
}) {
  return (
    <BaseMenu.Portal>
      <BaseMenu.Positioner align={align} side={side} sideOffset={sideOffset} className="z-50 outline-none">
        <BaseMenu.Popup
          className={cn(
            'flex max-h-[min(24rem,var(--available-height))] min-w-[var(--anchor-width)] flex-col overflow-y-auto rounded-md border border-border bg-surface py-1 text-text shadow-lg outline-none',
            className,
          )}
          {...props}
        >
          {children}
        </BaseMenu.Popup>
      </BaseMenu.Positioner>
    </BaseMenu.Portal>
  )
}

export function MenuItem({
  className,
  ...props
}: ComponentPropsWithoutRef<typeof BaseMenu.Item>) {
  return (
    <BaseMenu.Item
      className={cn(
        'flex cursor-pointer items-center gap-2 px-3 py-1.5 text-text no-underline outline-none select-none hover:no-underline data-[highlighted]:bg-bg',
        className,
      )}
      {...props}
    />
  )
}

export function MenuRadioItem({
  className,
  ...props
}: ComponentPropsWithoutRef<typeof BaseMenu.RadioItem>) {
  return (
    <BaseMenu.RadioItem
      className={cn(
        'flex w-full cursor-pointer items-center justify-between gap-2 px-3 py-1.5 text-left text-text outline-none select-none data-[checked]:bg-bg data-[checked]:font-semibold data-[highlighted]:bg-bg',
        className,
      )}
      {...props}
    />
  )
}

export function MenuSeparator({
  className,
  ...props
}: ComponentPropsWithoutRef<typeof BaseMenu.Separator>) {
  return <BaseMenu.Separator className={cn('my-1 h-px bg-border', className)} {...props} />
}
