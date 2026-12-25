import { Dialog as BaseDialog } from '@base-ui/react/dialog'
import { useRef, type ComponentPropsWithoutRef, type ReactNode } from 'react'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/cn'

/**
 * A modal for a small create form, such as a catalog's name and description: a Base UI
 * dialog. Confirmations use `AlertDialog`, and big objects get a page (`FormPage`).
 */
export const Dialog = BaseDialog.Root
export const DialogTrigger = BaseDialog.Trigger
export const DialogClose = BaseDialog.Close

/** The dialog's box: its title, an optional sentence under it, a close button, then the form. */
export function DialogContent({
  title,
  description,
  className,
  children,
  initialFocus,
  ...props
}: Omit<ComponentPropsWithoutRef<typeof BaseDialog.Popup>, 'title'> & {
  title: ReactNode
  description?: ReactNode
}) {
  const popup = useRef<HTMLDivElement>(null)
  // A form's first field, not the close button, unless the caller says otherwise.
  const firstField = () => {
    const field = popup.current?.querySelector<HTMLElement>(
      'input:not([type=hidden]):not(:disabled), textarea, select',
    )
    // Of radio buttons the chosen one, as the Tab key would.
    const chosen =
      field?.matches('[type=radio]') &&
      popup.current?.querySelector<HTMLElement>('input[type=radio]:checked')
    return chosen || field || true
  }
  return (
    <BaseDialog.Portal>
      <BaseDialog.Backdrop className="fixed inset-0 z-40 bg-black/45 transition-opacity data-[ending-style]:opacity-0 data-[starting-style]:opacity-0" />
      <BaseDialog.Popup
        className={cn(
          'fixed top-[max(2rem,12vh)] left-1/2 z-50 flex max-h-[calc(100dvh-4rem)] w-[min(32rem,calc(100vw-2rem))] -translate-x-1/2 flex-col gap-4 overflow-y-auto rounded-lg border border-border bg-surface p-6 text-text shadow-xl transition-opacity outline-none data-[ending-style]:opacity-0 data-[starting-style]:opacity-0',
          className,
        )}
        ref={popup}
        initialFocus={initialFocus ?? firstField}
        {...props}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex flex-col gap-1">
            <BaseDialog.Title className="m-0 text-lg font-semibold text-text">{title}</BaseDialog.Title>
            {description && (
              <BaseDialog.Description className="m-0 text-muted">{description}</BaseDialog.Description>
            )}
          </div>
          <BaseDialog.Close
            render={
              <Button
                type="button"
                variant="quiet"
                iconOnly
                aria-label="Close"
                className="-mt-0.5 -mr-1.5 border-transparent text-muted hover:text-text"
              />
            }
          >
            <Icon name="close" size={24} />
          </BaseDialog.Close>
        </div>
        {children}
      </BaseDialog.Popup>
    </BaseDialog.Portal>
  )
}

/** Cancel and the submit button, at the end of the dialog's form. */
export function DialogActions({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cn('mt-1 flex items-center justify-end gap-3', className)}>{children}</div>
}
