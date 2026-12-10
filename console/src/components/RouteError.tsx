import { useQueryErrorResetBoundary } from '@tanstack/react-query'
import { useRouter, type ErrorComponentProps } from '@tanstack/react-router'
import { useEffect } from 'react'
import { Button } from './Button'
import { Card } from './Card'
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
    <Card>
      <h2>Something went wrong</h2>
      <ErrorMessage error={error} />
      <Button type="button" onClick={() => router.invalidate()}>
        Try again
      </Button>
    </Card>
  )
}
