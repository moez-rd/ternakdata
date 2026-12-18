import { clsx, type ClassValue } from 'clsx'
import { extendTailwindMerge } from 'tailwind-merge'

// `text-code` is a font size from index.css's @theme; without this it would be taken for a
// color and dropped next to one such as `text-muted`.
const twMerge = extendTailwindMerge({
  extend: { classGroups: { 'font-size': [{ text: ['code'] }] } },
})

/** Combines conditional class names and resolves conflicting Tailwind utilities. */
export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}
