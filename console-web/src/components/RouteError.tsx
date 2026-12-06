import { useQueryErrorResetBoundary } from '@tanstack/react-query'
import { useRouter, type ErrorComponentProps } from '@tanstack/react-router'
import { useEffect } from 'react'
import { ErrorMessage } from './ErrorMessage'

/** Shown in place of a route whose loader or component threw. */
export function RouteError({ error }: ErrorComponentProps) {
  const router = useRouter()
  const queryErrorResetBoundary = useQueryErrorResetBoundary()

  // Lets useSuspenseQuery fetch again instead of rethrowing the cached error.
  useEffect(() => {
    queryErrorResetBoundary.reset()
  }, [queryErrorResetBoundary])

  return (
    <section className="card">
      <h2>Something went wrong</h2>
      <ErrorMessage error={error} />
      <button type="button" onClick={() => router.invalidate()}>
        Try again
      </button>
    </section>
  )
}
