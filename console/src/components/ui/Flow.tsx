import type { ReactNode } from 'react'

/** Where data comes from and where it goes: two `FlowNode`s joined by an arrow, with what
 * passes over it. The arrow points down on a narrow screen. */
export function Flow({
  from,
  over,
  to,
}: {
  from: ReactNode
  /** What passes: "4 tables". */
  over?: ReactNode
  to: ReactNode
}) {
  return (
    <div className="grid items-stretch md:grid-cols-[minmax(0,1fr)_88px_minmax(0,1fr)]">
      {from}
      <div className="relative flex items-center justify-center gap-2 text-accent max-md:py-1">
        {over && (
          <span className="text-center text-sm text-muted md:absolute md:inset-x-0 md:bottom-[calc(50%+8px)]">
            {over}
          </span>
        )}
        <svg
          width={88}
          height={16}
          viewBox="0 0 88 16"
          fill="none"
          stroke="currentColor"
          strokeWidth={2}
          aria-hidden="true"
          className="max-md:hidden"
        >
          <path d="M0 8h85M78 1l7 7-7 7" />
        </svg>
        <svg
          width={16}
          height={32}
          viewBox="0 0 16 32"
          fill="none"
          stroke="currentColor"
          strokeWidth={2}
          aria-hidden="true"
          className="md:hidden"
        >
          <path d="M8 0v29M1 22l7 7 7-7" />
        </svg>
      </div>
      {to}
    </div>
  )
}

/** One end of a `Flow`: its icon and title over its `Properties`. */
export function FlowNode({
  title,
  icon,
  children,
}: {
  title: string
  icon: ReactNode
  children: ReactNode
}) {
  return (
    <section className="flex min-w-0 flex-col gap-4 rounded-lg border border-border bg-surface p-5">
      <div className="flex items-center gap-3">
        {icon}
        <h2 className="m-0">{title}</h2>
      </div>
      {children}
    </section>
  )
}
