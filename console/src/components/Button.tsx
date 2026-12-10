import type { ButtonHTMLAttributes, Ref } from 'react'
import { buttonStyles, type ButtonVariant } from '../lib/styles'

export function Button({
  ref,
  variant = 'primary',
  className,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  ref?: Ref<HTMLButtonElement>
  variant?: ButtonVariant
}) {
  return <button ref={ref} className={buttonStyles(variant, className)} {...props} />
}
