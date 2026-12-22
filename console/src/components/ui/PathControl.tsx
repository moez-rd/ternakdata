import { Field } from '@base-ui/react/field'
import { Children, type ReactNode } from 'react'
import { cn } from '@/lib/cn'

/** For a control inside a `PathControl`, which draws the edge and the focus ring. */
export const PATH_PART =
  'h-[30px] border-0 bg-transparent focus-visible:outline-none data-[popup-open]:outline-none'

/** A place written as a path, such as catalog / namespace: controls in one frame, a slash
 * between them. Give each control `PATH_PART`. The last one takes the label and the error of the
 * `Field` around it; give the others an `aria-label`. */
export function PathControl({ invalid, children }: { invalid?: boolean; children: ReactNode }) {
  const parts = Children.toArray(children)
  return (
    <div
      className={cn(
        'flex h-8 items-center rounded-md border border-border-field bg-bg focus-within:outline-3 focus-within:-outline-offset-1 focus-within:outline-accent has-[[aria-invalid=true]]:border-danger',
        invalid && 'border-danger',
      )}
    >
      {parts.map((part, index) => (
        <div key={index} className={cn('flex min-w-0 items-center', index > 0 && 'flex-1')}>
          {index > 0 && (
            <span aria-hidden="true" className="text-border-field">
              /
            </span>
          )}
          {index < parts.length - 1 ? <Field.Root className="contents">{part}</Field.Root> : part}
        </div>
      ))}
    </div>
  )
}
