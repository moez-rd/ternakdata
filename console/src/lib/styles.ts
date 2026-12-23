import { cn } from '@/lib/cn'

export type ButtonVariant = 'primary' | 'quiet' | 'danger' | 'link'

/** `md` (32px) is every control's height; `sm` (24px) is for actions in table rows and beside text. */
export type ControlSize = 'md' | 'sm'

export interface ButtonShape {
  size?: ControlSize
  /** A square button holding only an icon; give it an `aria-label`. */
  iconOnly?: boolean
}

const BUTTON_BASE =
  'inline-flex shrink-0 items-center justify-center rounded-md font-semibold whitespace-nowrap transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-50 no-underline hover:no-underline'

const BUTTON_SIZES: Record<ControlSize, { label: string; icon: string }> = {
  md: { label: 'h-8 gap-1.5 px-4', icon: 'size-8' },
  sm: { label: 'h-6 gap-1 px-3 text-sm', icon: 'size-6' },
}

const BUTTON_VARIANTS: Record<ButtonVariant, string> = {
  primary: 'bg-accent text-accent-text hover:not-disabled:bg-accent-hover',
  quiet: 'border border-border bg-transparent text-text hover:not-disabled:bg-bg',
  danger: 'bg-danger text-danger-text hover:not-disabled:opacity-90',
  link: 'h-auto rounded-none p-0 text-accent underline hover:underline',
}

/** Class list for button-styled elements, including router `<Link>` actions. */
export function buttonStyles(
  variant: ButtonVariant = 'primary',
  className?: string,
  { size = 'md', iconOnly = false }: ButtonShape = {},
) {
  const sizes = BUTTON_SIZES[size]
  return cn(BUTTON_BASE, iconOnly ? sizes.icon : sizes.label, BUTTON_VARIANTS[variant], className)
}

/** How a text control looks: its edge, fill, placeholder, focus ring and error. */
export const INPUT_STYLE = cn(
  'rounded-md border border-border-field bg-bg px-3 py-1 font-[inherit] text-text placeholder:text-muted placeholder:opacity-100 aria-invalid:border-danger disabled:cursor-not-allowed disabled:opacity-50',
  // A 3px ring that covers the 1px border and grows 2px outside it, so it hugs the field.
  'focus-visible:outline-3 focus-visible:-outline-offset-1 focus-visible:outline-accent',
)
