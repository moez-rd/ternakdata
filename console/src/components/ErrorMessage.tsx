import { Icon } from '@/components/Icon'

export function ErrorMessage({ error }: { error: unknown }) {
  if (!error) {
    return null
  }
  return (
    <p className="flex items-start gap-2 text-danger" role="alert">
      <Icon name="error" className="mt-0.5" />
      <span>{error instanceof Error ? error.message : String(error)}</span>
    </p>
  )
}
