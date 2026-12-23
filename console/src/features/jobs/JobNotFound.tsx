import { EmptyState } from '@/components/ui/EmptyState'

export function JobNotFound({ id }: { id: string }) {
  return (
    <>
      <h1 className="sr-only">Job</h1>
      <EmptyState title="Job not found" className="m-8">
        There is no job with the id <code>{id}</code> in this project.
      </EmptyState>
    </>
  )
}
