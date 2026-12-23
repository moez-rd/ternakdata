import { Input as BaseInput } from '@base-ui/react/input'
import type { ComponentPropsWithRef } from 'react'
import { cn } from '@/lib/cn'
import { INPUT_STYLE } from '@/lib/styles'

/** A line of text, a number, a date: 32px tall, as every control. In a form, inside a `Field`. */
export function Input({ className, ...props }: ComponentPropsWithRef<typeof BaseInput>) {
  return <BaseInput className={cn(INPUT_STYLE, className as string)} {...props} />
}

/** Several lines of text. */
export function Textarea({ className, ...props }: ComponentPropsWithRef<'textarea'>) {
  return (
    <BaseInput render={<textarea {...props} />} className={cn(INPUT_STYLE, className)} />
  )
}
