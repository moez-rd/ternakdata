import { useState } from 'react'

export type Who = { email: string } | { subject: string }

/**
 * Picks someone to add: a person by email, or a service account by its subject (the `sub`
 * in the tokens the IdP gives it). Returns the fields and the value to send.
 */
export function useWhoFields() {
  const [kind, setKind] = useState<'email' | 'subject'>('email')
  const [value, setValue] = useState('')
  const who: Who = kind === 'email' ? { email: value } : { subject: value }

  const fields = (
    <>
      <label>
        Who
        <select
          value={kind}
          onChange={(event) => setKind(event.target.value as 'email' | 'subject')}
        >
          <option value="email">A person, by email</option>
          <option value="subject">
            A service account, by its subject at the identity provider
          </option>
        </select>
      </label>
      <label>
        {kind === 'email' ? 'Email' : 'Subject'}
        <input
          required
          type={kind === 'email' ? 'email' : 'text'}
          autoComplete="off"
          value={value}
          onChange={(event) => setValue(event.target.value)}
        />
        <small className="muted">
          {kind === 'email'
            ? 'They get in at their first login, once the identity provider has verified it.'
            : 'The sub claim of the tokens it gets with its client credentials. For an app, a ' +
              'scheduled job or an AI agent.'}
        </small>
      </label>
    </>
  )

  return { who, fields, reset: () => setValue('') }
}
