import type { ComponentPropsWithRef, ReactNode } from 'react'
import { cn } from '@/lib/cn'

/**
 * A notebook's cell, in the editor and in a run's output: its number at the left, then a
 * border around the code and its results. The cell with the focus has the accent color.
 */
export function CellFrame({
  number,
  sql = false,
  quiet = false,
  controls,
  className,
  children,
  ...props
}: ComponentPropsWithRef<'div'> & {
  /** As the reader sees it: `1` in the editor, `[1]` once it ran. Hidden from screen readers:
   * name the cell with `aria-label`. */
  number?: string
  /** Marks a SQL cell. Python is the default, so it has no mark. */
  sql?: boolean
  /** No border or number until the pointer or the focus is on it, as for text. */
  quiet?: boolean
  /** Buttons on the top right edge of the border: `CellFrame` places and shows them. */
  controls?: ReactNode
}) {
  return (
    <div
      role="group"
      className={cn(
        'group/cell relative grid grid-cols-[2.25rem_minmax(0,1fr)] gap-x-3 max-md:grid-cols-[2rem_minmax(0,1fr)] max-md:gap-x-1.5',
        className,
      )}
      {...props}
    >
      <div
        aria-hidden
        className={cn(
          'pt-[0.6875rem] text-right font-mono text-sm leading-5 text-muted tabular-nums select-none',
          ACTIVE.number,
          quiet && 'opacity-0 group-hover/cell:opacity-100',
          quiet && ACTIVE.visible,
        )}
      >
        {number}
        {sql && <span className="block font-sans text-sm font-medium">SQL</span>}
      </div>
      <div
        className={cn(
          'relative rounded-lg border transition-colors',
          quiet
            ? 'border-transparent group-hover/cell:border-border'
            : 'border-border group-hover/cell:border-border-field',
          ACTIVE.border,
        )}
      >
        {controls && (
          <div
            className={cn(
              // Above the top edge, over the space between two cells: never over the code.
              'pointer-events-none absolute right-2.5 bottom-[calc(100%-0.5rem)] z-20 flex items-center gap-0.5 rounded-lg border border-border bg-surface p-0.5 opacity-0 shadow-sm transition-opacity group-hover/cell:pointer-events-auto group-hover/cell:opacity-100',
              ACTIVE.visible,
              // A touch screen has no pointer to show them: the cell last touched keeps them.
              '[@media(hover:none)]:group-data-selected/cell:pointer-events-auto [@media(hover:none)]:group-data-selected/cell:opacity-100',
            )}
          >
            {controls}
          </div>
        )}
        <div className="overflow-hidden rounded-[7px]">{children}</div>
      </div>
    </div>
  )
}

/** With the focus in the cell, or in the list of its open menu, which is outside it. */
const ACTIVE = {
  border:
    'group-focus-within/cell:border-accent group-hover/cell:group-focus-within/cell:border-accent group-has-data-popup-open/cell:border-accent',
  number: 'group-focus-within/cell:text-accent group-has-data-popup-open/cell:text-accent',
  visible:
    'group-focus-within/cell:pointer-events-auto group-focus-within/cell:opacity-100 group-has-data-popup-open/cell:pointer-events-auto group-has-data-popup-open/cell:opacity-100',
}
