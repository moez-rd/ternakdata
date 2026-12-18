import { Tooltip as BaseTooltip } from '@base-ui/react/tooltip'
import type { ReactElement, ReactNode } from 'react'

/** Lets tooltips in a group open at once after the first, as in an icon rail. */
export const TooltipProvider = BaseTooltip.Provider

/**
 * A short label shown on hover and focus. Only for controls that already have an accessible
 * name, such as an icon-only link with `aria-label`: a tooltip is never the only label.
 */
export function Tooltip({
  label,
  side = 'top',
  children,
}: {
  label: ReactNode
  side?: 'top' | 'right' | 'bottom' | 'left'
  /** The control: one element that takes a ref and props, such as a `<Link>` or `<button>`. */
  children: ReactElement<Record<string, unknown>>
}) {
  return (
    <BaseTooltip.Root>
      <BaseTooltip.Trigger render={children} />
      <BaseTooltip.Portal>
        <BaseTooltip.Positioner side={side} sideOffset={8} className="z-50">
          <BaseTooltip.Popup className="rounded-sm bg-text px-2 py-1 text-xs font-medium text-bg shadow-md">
            {label}
          </BaseTooltip.Popup>
        </BaseTooltip.Positioner>
      </BaseTooltip.Portal>
    </BaseTooltip.Root>
  )
}
