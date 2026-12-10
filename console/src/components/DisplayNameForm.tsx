import type { UseMutationResult } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Button } from './Button'
import { Card } from './Card'
import { ErrorMessage } from './ErrorMessage'

/**
 * Renames a project, catalog, connection, pipeline or transformation. Only the display name
 * can change; the slug never does.
 */
export function DisplayNameForm({
  displayName,
  rename,
}: {
  displayName: string
  rename: UseMutationResult<{ display_name: string }, Error, string>
}) {
  const [value, setValue] = useState(displayName)

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    // The API trims the name; show what it saved.
    rename.mutate(value, { onSuccess: (saved) => setValue(saved.display_name) })
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>Display name</h2>
      <label>
        Display name
        <input
          required
          maxLength={100}
          value={value}
          onChange={(event) => setValue(event.target.value)}
        />
      </label>
      <ErrorMessage error={rename.error} />
      <Button type="submit" disabled={rename.isPending || value.trim() === displayName}>
        {rename.isPending ? 'Saving…' : 'Save'}
      </Button>
    </Card>
  )
}
