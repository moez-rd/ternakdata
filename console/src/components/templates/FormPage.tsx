import { Link, useBlocker, type LinkProps } from '@tanstack/react-router'
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Icon } from '@/components/Icon'
import { TemplateHeader } from '@/components/templates/TemplateHeader'
import {
  AlertDialog,
  AlertDialogActions,
  AlertDialogClose,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogTitle,
} from '@/components/ui/AlertDialog'
import type { BreadcrumbItem } from '@/components/ui/Breadcrumb'
import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/cn'
import { buttonStyles } from '@/lib/styles'

/** One step of a form in steps. */
export interface FormStep {
  label: string
  /** What was chosen in it, shown once it is done: "Shop DB". */
  value?: string
}

/** The column a form is in, and what stands in for it, such as "Only owners create ...". */
const COLUMN = 'mx-auto flex w-full max-w-[784px] flex-col gap-6 px-8 pt-6 pb-8 max-md:px-4'

/**
 * The Form template: the page that creates or edits a big object, such as a connection. A
 * centered 720px column of cards (`FormSection`), and Cancel and the submit button in a bar at
 * the bottom of the window. Errors go under the fields (`Field`) after a submit. Small
 * objects are created and edited in a `Dialog` instead.
 *
 * With `steps` it shows one step at a time: submitting goes on to the next, and only the last
 * one submits the form. The page keeps the step in its address, so the browser's Back works.
 */
export function FormPage({
  breadcrumb,
  title,
  onSubmit,
  check,
  submitLabel,
  pending,
  problem,
  error,
  cancel,
  extraActions,
  note,
  dirty = false,
  steps,
  children,
}: {
  breadcrumb: BreadcrumbItem[]
  /** "Create connection". */
  title: string
  onSubmit: (event: FormEvent<HTMLFormElement>) => void
  /** The page's own checks of its fields, for what the browser does not check: shows what is
   * wrong under them, and says whether all is right. */
  check?: () => boolean
  /** Usually the title: "Create connection". */
  submitLabel: string
  pending?: boolean
  /** Why the form, or its step, cannot be submitted yet, when no field says so: "pick at
   * least one table". Shown once a submit is tried. */
  problem?: string | null
  /** A failed submit, shown under the sections. */
  error?: unknown
  /** Where Cancel leads: the list, or the object being edited. */
  cancel: { to: LinkProps['to']; params?: Record<string, string> }
  /** Buttons before the submit button, such as "Check connection". */
  extraActions?: ReactNode
  /** What submitting does besides, in the bar: "Also publishes version 1 of the code." */
  note?: ReactNode
  /** Whether something typed would be lost: leaving then asks first. Navigate with
   * `ignoreBlocker` after saving. */
  dirty?: boolean
  steps?: { items: FormStep[]; current: number; onGo: (index: number) => void }
  children: ReactNode
}) {
  const current = steps?.current ?? 0
  const last = !steps || current === steps.items.length - 1
  // The step a submit was refused in.
  const [refused, setRefused] = useState<number | null>(null)
  const content = useRef<HTMLDivElement>(null)
  const shown = useRef(current)
  const failure = useRef<HTMLDivElement>(null)
  const wasPending = useRef(false)

  useEffect(() => {
    if (shown.current !== current) {
      shown.current = current
      window.scrollTo(0, 0)
      content.current?.focus({ preventScroll: true })
    }
  }, [current])

  // The bar's button can be far from what went wrong.
  useEffect(() => {
    if (wasPending.current && !pending && content.current && !focusFirstError(content.current)) {
      failure.current?.firstElementChild?.scrollIntoView({ block: 'center' })
    }
    wasPending.current = Boolean(pending)
  }, [pending])

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    // Tells each field it is invalid; a Field then shows why.
    const valid = form.reportValidity()
    if (check?.() === false || !valid) {
      requestAnimationFrame(() => focusFirstError(form))
      return
    }
    if (problem) {
      setRefused(current)
      return
    }
    setRefused(null)
    if (steps && !last) {
      steps.onGo(current + 1)
    } else {
      onSubmit(event)
    }
  }

  return (
    <form
      noValidate
      onSubmit={submit}
      className="flex min-h-[calc(100dvh-var(--mobile-bar))] flex-col md:min-h-dvh"
    >
      <div className={cn(COLUMN, 'flex-1')}>
        <TemplateHeader breadcrumb={breadcrumb} title={title} />
        {steps && <Steps {...steps} />}
        <div ref={content} tabIndex={-1} className="flex flex-col gap-4 outline-none">
          {children}
          {problem && refused === current && (
            <ErrorMessage error={`${last ? 'To save it' : 'To go on'}: ${problem}.`} />
          )}
          <div ref={failure} className="empty:hidden">
            <ErrorMessage error={error} />
          </div>
        </div>
      </div>
      <div className="sticky bottom-0 z-10 border-t border-border bg-bg">
        <div className="mx-auto flex w-full max-w-[784px] flex-wrap items-center justify-end gap-3 px-8 py-3 max-md:px-4">
          {note ? (
            <span className="mr-auto text-muted max-sm:w-full">{note}</span>
          ) : (
            dirty && !steps && <span className="mr-auto text-muted">Unsaved changes</span>
          )}
          <Link to={cancel.to} params={cancel.params as never} className={buttonStyles('quiet')}>
            Cancel
          </Link>
          {extraActions}
          {steps && current > 0 && (
            <Button type="button" variant="quiet" onClick={() => steps.onGo(current - 1)}>
              Back
            </Button>
          )}
          <Button type="submit" disabled={pending}>
            {last ? submitLabel : 'Next'}
          </Button>
        </div>
      </div>
      <LeaveGuard dirty={dirty} />
    </form>
  )
}

/** Moves the focus to the first field that is wrong, if there is one. */
function focusFirstError(form: HTMLElement): boolean {
  const field = form.querySelector<HTMLElement>(
    'input:invalid, textarea:invalid, [aria-invalid=true]:not([aria-hidden=true]), [data-error]',
  )
  // A tree or a group of choices takes the focus on one of its items.
  const target = field?.matches('input, textarea, button')
    ? field
    : field?.querySelector<HTMLElement>('[tabindex="0"], input, button')
  target?.focus({ preventScroll: true })
  // The browser would leave it behind the bar.
  field?.scrollIntoView({ block: 'center' })
  return field !== null
}

/** The page of a form that cannot be shown: its header, and why. */
export function FormNotice({
  breadcrumb,
  title,
  children,
}: {
  breadcrumb: BreadcrumbItem[]
  title: string
  children: ReactNode
}) {
  return (
    <div className={COLUMN}>
      <TemplateHeader breadcrumb={breadcrumb} title={title} />
      <div>{children}</div>
    </div>
  )
}

/** One card of a `FormPage`: a heading, `aside` beside it, and its fields. */
export function FormSection({
  title,
  aside,
  children,
}: {
  title: string
  /** A few words about the section, such as "4 selected". */
  aside?: ReactNode
  children: ReactNode
}) {
  return (
    <section className="flex min-w-0 flex-col gap-4 rounded-lg border border-border bg-surface p-5 [&_fieldset]:flex [&_fieldset]:flex-col [&_fieldset]:gap-4 [&_fieldset>button]:self-start [&>*]:m-0 [&>*]:max-w-none [&>button]:self-start">
      <div className="flex items-center justify-between gap-3">
        <h2 className="m-0">{title}</h2>
        {aside && <span className="text-sm text-muted">{aside}</span>}
      </div>
      {children}
    </section>
  )
}

/** Where a form in steps is. A step that is done shows what was chosen, and leads back to it. */
function Steps({
  items,
  current,
  onGo,
}: {
  items: FormStep[]
  current: number
  onGo: (index: number) => void
}) {
  return (
    <nav aria-label="Steps">
      <ol className="m-0 grid list-none auto-cols-fr grid-flow-col gap-2 p-0">
        {items.map((step, index) => {
          const done = index < current
          const body = (
            <>
              <span
                className={cn(
                  'flex items-center gap-1.5',
                  index === current ? 'font-semibold' : 'font-medium',
                  index > current && 'text-muted',
                )}
              >
                {done && <Icon name="check" className="shrink-0 text-accent max-sm:hidden" />}
                <span className="truncate">{step.label}</span>
              </span>
              <span className="truncate text-sm font-normal text-muted">
                {done && step.value ? step.value : `Step ${index + 1} of ${items.length}`}
              </span>
            </>
          )
          const style = cn(
            'flex w-full min-w-0 flex-col border-t-[3px] pt-2 text-left',
            index <= current ? 'border-accent' : 'border-border',
          )
          return (
            <li key={step.label} aria-current={index === current ? 'step' : undefined} className="min-w-0">
              {done ? (
                <button
                  type="button"
                  className={cn(
                    style,
                    'hover:bg-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent',
                  )}
                  onClick={() => onGo(index)}
                >
                  {body}
                </button>
              ) : (
                <div className={style}>{body}</div>
              )}
            </li>
          )
        })}
      </ol>
    </nav>
  )
}

/** Asks before leaving a page with something typed in it. Moving between steps is not leaving. */
function LeaveGuard({ dirty }: { dirty: boolean }) {
  const blocker = useBlocker({
    shouldBlockFn: ({ current, next }) => dirty && current.pathname !== next.pathname,
    enableBeforeUnload: dirty,
    withResolver: true,
  })
  return (
    <AlertDialog
      open={blocker.status === 'blocked'}
      onOpenChange={(open) => {
        if (!open) {
          blocker.reset?.()
        }
      }}
    >
      <AlertDialogContent>
        <AlertDialogTitle>Leave without saving?</AlertDialogTitle>
        <AlertDialogDescription>What you entered on this page is lost.</AlertDialogDescription>
        <AlertDialogActions>
          <AlertDialogClose render={<Button type="button" variant="quiet" />}>Stay</AlertDialogClose>
          <Button type="button" variant="danger" onClick={() => blocker.proceed?.()}>
            Leave
          </Button>
        </AlertDialogActions>
      </AlertDialogContent>
    </AlertDialog>
  )
}
