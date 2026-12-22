import { EmptyState } from '@/components/ui/EmptyState'

export function IngestionNotFound({ id }: { id: string }) {
  return (
    <>
      <h1 className="sr-only">Ingestion</h1>
      <EmptyState title="Ingestion not found" className="m-8">
        There is no ingestion with the id <code>{id}</code> in this project.
      </EmptyState>
    </>
  )
}
