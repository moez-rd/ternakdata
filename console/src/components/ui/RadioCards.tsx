import { Radio } from '@base-ui/react/radio'
import { RadioGroup as BaseRadioGroup } from '@base-ui/react/radio-group'
import { useId, type ReactNode } from 'react'
import { cn } from '@/lib/cn'

export interface RadioCard<T extends string> {
  value: T
  title: string
  /** What choosing it means, in a line or two. */
  hint?: string
  /** Shown large above the title, such as a brand's logo. */
  icon?: ReactNode
}

/** One of a few kinds, each a card: `columns` in a row, one under another on a phone. */
export function RadioCards<T extends string>({
  label,
  value,
  onValueChange,
  options,
  columns = 3,
}: {
  label: string
  value: T
  onValueChange: (value: T) => void
  options: readonly RadioCard<T>[]
  columns?: 2 | 3
}) {
  const id = useId()
  const title = (option: RadioCard<T>) => (
    <span id={`${id}-${option.value}`} className="font-medium">
      {option.title}
    </span>
  )

  return (
    <BaseRadioGroup
      aria-label={label}
      value={value}
      onValueChange={(next) => onValueChange(next as T)}
      className={cn('grid gap-3', columns === 2 ? 'sm:grid-cols-2' : 'sm:grid-cols-3')}
    >
      {options.map((option) => (
        <label
          key={option.value}
          className={cn(
            'flex cursor-pointer flex-col rounded-md border border-border-field bg-surface p-3 transition-colors has-[[data-checked]]:border-accent has-[[data-checked]]:bg-info-bg/50 has-[[data-checked]]:ring-1 has-[[data-checked]]:ring-accent has-[[data-checked]]:ring-inset',
            option.icon ? 'gap-2' : 'gap-1',
          )}
        >
          <span className="flex items-start justify-between gap-2">
            {option.icon ?? title(option)}
            <Radio.Root
              value={option.value}
              aria-labelledby={`${id}-${option.value}`}
              aria-describedby={option.hint && `${id}-${option.value}-hint`}
              className="mt-[3px] inline-flex h-4 w-4 shrink-0 rounded-full border border-border-field bg-bg transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent data-[checked]:border-[5px] data-[checked]:border-accent"
            />
          </span>
          {option.icon && title(option)}
          {option.hint && (
            <span id={`${id}-${option.value}-hint`} className="text-sm font-normal text-muted">
              {option.hint}
            </span>
          )}
        </label>
      ))}
    </BaseRadioGroup>
  )
}
