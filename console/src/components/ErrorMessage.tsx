import { Icon } from './Icon'

export function ErrorMessage({ error }: { error: unknown }) {
  if (!error) {
    return null
  }
  return (
    <p className="error" role="alert">
      <Icon name="error" />
      <span>{error instanceof Error ? error.message : String(error)}</span>
    </p>
  )
}
