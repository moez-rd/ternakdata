import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { meQuery } from '../api/me'
import { SLUG_PATTERN } from '../lib/slug'

export type Who = { email: string } | { name: string } | { subject: string }
type Kind = 'email' | 'name' | 'subject'

const KINDS: Record<Kind, { option: string; label: string; help: string }> = {
  email: {
    option: 'A person, by email',
    label: 'Email',
    help: 'They get in at their first login, once the identity provider has verified it.',
  },
  name: {
    option: 'A service account, by name',
    label: 'Name',
    help: 'A platform admin creates service accounts, under Service accounts.',
  },
  subject: {
    option: 'A service account, by its subject at the identity provider',
    label: 'Subject',
    help:
      'The sub claim of the tokens it gets with its client credentials. It is registered now, ' +
      'if it is not yet.',
  },
}

/**
 * Picks someone to add: a person by email, or a service account by name or, with an
 * identity provider, by its subject (the `sub` in the tokens the IdP gives it). Returns the
 * fields and the value to send.
 */
export function useWhoFields() {
  const { data: me } = useQuery(meQuery())
  const [kind, setKind] = useState<Kind>('email')
  const [value, setValue] = useState('')
  const who: Who =
    kind === 'email' ? { email: value } : kind === 'name' ? { name: value } : { subject: value }
  const kinds = (Object.keys(KINDS) as Kind[]).filter((k) => k !== 'subject' || me?.auth_enabled)

  const fields = (
    <>
      <label>
        Who
        <select value={kind} onChange={(event) => setKind(event.target.value as Kind)}>
          {kinds.map((k) => (
            <option key={k} value={k}>
              {KINDS[k].option}
            </option>
          ))}
        </select>
      </label>
      <label>
        {KINDS[kind].label}
        <input
          required
          type={kind === 'email' ? 'email' : 'text'}
          pattern={kind === 'name' ? SLUG_PATTERN : undefined}
          autoComplete="off"
          value={value}
          onChange={(event) => setValue(event.target.value)}
        />
        <small className="text-muted">{KINDS[kind].help}</small>
      </label>
    </>
  )

  return { who, fields, reset: () => setValue('') }
}
