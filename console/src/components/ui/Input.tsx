import { Input as BaseInput } from '@base-ui/react/input'
import type { ComponentPropsWithRef } from 'react'
import { cn } from '@/lib/cn'

/** How a text control looks: its edge, fill, placeholder, focus ring and error. */
const STYLE = cn(
  'rounded-md border border-border-field bg-bg px-3 py-1 font-[inherit] text-text placeholder:text-muted placeholder:opacity-100 aria-invalid:border-danger disabled:cursor-not-allowed disabled:opacity-50',
  // A 3px ring that covers the 1px border and grows 2px outside it, so it hugs the field.
  'focus-visible:outline-3 focus-visible:-outline-offset-1 focus-visible:outline-accent',
)

/** A line of text, a number, a date: 32px tall, as every control. In a form, inside a `Field`. */
export function Input({ className, ...props }: ComponentPropsWithRef<typeof BaseInput>) {
  return <BaseInput className={cn(STYLE, className as string)} {...props} />
}

/** Several lines of text. */
export function Textarea({ className, ...props }: ComponentPropsWithRef<'textarea'>) {
  return (
    <BaseInput render={<textarea {...props} />} className={cn(STYLE, className)} />
  )
}
