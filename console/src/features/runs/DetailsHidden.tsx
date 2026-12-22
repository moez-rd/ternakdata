import { EmptyState } from '@/components/ui/EmptyState'

/** Stands in for what a run's details would show, to a caller who may not see them. */
export function DetailsHidden({ reason }: { reason: string }) {
  return (
    <EmptyState title="Details hidden">
      {reason} A run's parameters, error, result, log and output can hold data.
    </EmptyState>
  )
}
