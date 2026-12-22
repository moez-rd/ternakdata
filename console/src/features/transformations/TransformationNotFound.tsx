import { EmptyState } from '@/components/ui/EmptyState'

export function TransformationNotFound({ id }: { id: string }) {
  return (
    <>
      <h1 className="sr-only">Transformation</h1>
      <EmptyState title="Transformation not found" className="m-8">
        There is no transformation with the id <code>{id}</code> in this project.
      </EmptyState>
    </>
  )
}
