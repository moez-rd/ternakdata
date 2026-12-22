import { useId } from 'react'
import { Icon } from '@/components/Icon'
import { cn } from '@/lib/cn'
import { Input } from '@/components/ui/Input'

/** A search field that filters what is shown, with a search icon and a hidden label. */
export function FilterInput({
  label,
  value,
  onChange,
  placeholder,
  className,
}: {
  /** The field's name for screen readers: "Filter ingestions". */
  label: string
  value: string
  onChange: (value: string) => void
  placeholder?: string
  className?: string
}) {
  const id = useId()
  return (
    <div className={cn('relative flex items-center', className)}>
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <Icon name="search" className="pointer-events-none absolute left-3 text-muted" />
      <Input
        id={id}
        type="search"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder ?? label}
        className="w-full pl-9"
      />
    </div>
  )
}
