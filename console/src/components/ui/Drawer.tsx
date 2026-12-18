import { Drawer as BaseDrawer } from '@base-ui/react/drawer'
import type { ReactNode } from 'react'

/**
 * A panel that slides in from the left over the page, a Base UI drawer: focus moves into it,
 * Escape, the backdrop or a swipe to the left closes it. For the sidebar on small screens.
 */
export function Drawer({
  open,
  onOpenChange,
  title,
  children,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** The panel's accessible name; not shown. */
  title: string
  children: ReactNode
}) {
  return (
    <BaseDrawer.Root open={open} onOpenChange={onOpenChange} swipeDirection="left">
      <BaseDrawer.Portal>
        <BaseDrawer.Backdrop className="fixed inset-0 z-40 bg-black/40 transition-opacity duration-200 data-[ending-style]:opacity-0 data-[starting-style]:opacity-0" />
        <BaseDrawer.Viewport className="fixed inset-0 z-50 flex justify-start">
          <BaseDrawer.Popup className="flex h-full w-72 max-w-[calc(100vw-3rem)] flex-col overflow-y-auto border-r border-border bg-surface text-text shadow-lg outline-none [transform:translateX(var(--drawer-swipe-movement-x))] transition-transform duration-200 data-[ending-style]:[transform:translateX(-100%)] data-[starting-style]:[transform:translateX(-100%)] data-[swiping]:select-none motion-reduce:transition-none">
            <BaseDrawer.Title className="sr-only">{title}</BaseDrawer.Title>
            {children}
          </BaseDrawer.Popup>
        </BaseDrawer.Viewport>
      </BaseDrawer.Portal>
    </BaseDrawer.Root>
  )
}
