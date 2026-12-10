import { Field as BaseField } from '@base-ui/react/field'
import { Fieldset as BaseFieldset } from '@base-ui/react/fieldset'
import { Input as BaseInput } from '@base-ui/react/input'
import type { ComponentPropsWithoutRef } from 'react'
import { cn } from '@/lib/cn'

export function Field({
  className,
  ...props
}: ComponentPropsWithoutRef<typeof BaseField.Root>) {
  return (
    <BaseField.Root
      className={cn('mb-4 flex max-w-[28rem] flex-col gap-1', className)}
      {...props}
    />
  )
}

export function FieldLabel({
  className,
  ...props
}: ComponentPropsWithoutRef<typeof BaseField.Label>) {
  return (
    <BaseField.Label className={cn('m-0 font-medium text-text', className)} {...props} />
  )
}

export function FieldDescription({
  className,
  ...props
}: ComponentPropsWithoutRef<typeof BaseField.Description>) {
  return (
    <BaseField.Description
      className={cn('m-0 text-xs font-normal text-muted', className)}
      {...props}
    />
  )
}

export function FieldInput({
  className,
  ...props
}: ComponentPropsWithoutRef<typeof BaseInput>) {
  return <BaseInput className={cn(className)} {...props} />
}

export function Fieldset({
  className,
  ...props
}: ComponentPropsWithoutRef<typeof BaseFieldset.Root>) {
  return <BaseFieldset.Root className={cn('m-0 mb-4 min-w-0 border-0 p-0', className)} {...props} />
}

export function FieldsetLegend({
  className,
  ...props
}: ComponentPropsWithoutRef<typeof BaseFieldset.Legend>) {
  return (
    <BaseFieldset.Legend
      className={cn('mb-2 font-semibold text-text', className)}
      {...props}
    />
  )
}
