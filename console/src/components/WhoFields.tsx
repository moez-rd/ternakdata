import { useState } from 'react'
import { ACCOUNT_NAME_PATTERN } from '@/lib/accountName'
import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
import { Select } from '@/components/ui/Select'

export type Who = { email: string } | { name: string }
type Kind = 'email' | 'name'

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
}

/** Picks someone to add: a person by email, or a service account by name. Returns the
 * fields and the value to send. */
export function useWhoFields() {
  const [kind, setKind] = useState<Kind>('email')
  const [value, setValue] = useState('')
  const who: Who = kind === 'email' ? { email: value } : { name: value }
  const kinds = Object.keys(KINDS) as Kind[]

  const fields = (
    <>
      <Field label="Who">
        <Select
          value={kind}
          onValueChange={setKind}
          options={kinds.map((k) => ({ value: k, label: KINDS[k].option }))}
        />
      </Field>
      <Field label={KINDS[kind].label} hint={KINDS[kind].help}>
        <Input
          required
          type={kind === 'email' ? 'email' : 'text'}
          pattern={kind === 'name' ? ACCOUNT_NAME_PATTERN : undefined}
          autoComplete="off"
          value={value}
          onChange={(event) => setValue(event.target.value)}
        />
      </Field>
    </>
  )

  return { who, fields, reset: () => setValue('') }
}
