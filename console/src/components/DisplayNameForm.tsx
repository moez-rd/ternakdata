import type { UseMutationResult } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { toast } from '@/lib/toast'
import { ErrorMessage } from '@/components/ErrorMessage'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Field, FieldInput, FieldLabel } from '@/components/ui/Field'

/**
 * Renames a project, catalog, connection, ingestion or transformation. Only the display name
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
    rename.mutate(value, {
      onSuccess: (saved) => {
        setValue(saved.display_name)
        toast.add({ title: 'Display name saved.' })
      },
    })
  }

  return (
    <Card as="form" onSubmit={onSubmit}>
      <h2>Display name</h2>
      <Field>
        <FieldLabel>Display name</FieldLabel>
        <FieldInput
          required
          maxLength={100}
          value={value}
          onChange={(event) => setValue(event.target.value)}
        />
      </Field>
      <ErrorMessage error={rename.error} />
      <Button type="submit" disabled={rename.isPending || value.trim() === displayName}>
        {rename.isPending ? 'Saving…' : 'Save'}
      </Button>
    </Card>
  )
}
