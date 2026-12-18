import { Link, type LinkProps } from '@tanstack/react-router'
import type { FormEvent, ReactNode } from 'react'
import { ErrorMessage } from '@/components/ErrorMessage'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { Button } from '@/components/ui/Button'
import { buttonStyles } from '@/lib/styles'

/**
 * The Form template: the page that creates a big object, such as a connection. At most 640px
 * wide; sections in cards (`FormSection`); then Cancel, any extra actions and the submit
 * button, "Create X". Small objects are created in a `Dialog` instead.
 */
export function FormPage({
  breadcrumb,
  title,
  onSubmit,
  submitLabel,
  pending,
  error,
  cancel,
  extraActions,
  children,
}: {
  breadcrumb: BreadcrumbItem[]
  /** "Create connection". */
  title: string
  onSubmit: (event: FormEvent<HTMLFormElement>) => void
  /** Usually the title: "Create connection". */
  submitLabel: string
  pending?: boolean
  /** A failed submit, shown above the buttons. */
  error?: unknown
  /** Where Cancel leads, usually the list. */
  cancel: { to: LinkProps['to']; params?: Record<string, string> }
  /** Buttons before the submit button, such as "Check connection". */
  extraActions?: ReactNode
  children: ReactNode
}) {
  return (
    <div className="flex max-w-[640px] flex-col gap-5 px-8 pt-6 pb-12 max-md:px-4">
      <TemplateHeader breadcrumb={breadcrumb} title={title} />
      <form onSubmit={onSubmit} className="flex flex-col gap-4">
        {children}
        <ErrorMessage error={error} />
        <div className="flex flex-wrap justify-end gap-3">
          <Link to={cancel.to} params={cancel.params as never} className={buttonStyles('quiet')}>
            Cancel
          </Link>
          {extraActions}
          <Button type="submit" disabled={pending}>
            {submitLabel}
          </Button>
        </div>
      </form>
    </div>
  )
}

/** One card of a `FormPage`: a heading and its fields. */
export function FormSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-4 rounded-lg border border-border bg-surface p-5 [&>*]:m-0 [&>*]:max-w-none">
      <h2 className="m-0">{title}</h2>
      {children}
    </section>
  )
}
