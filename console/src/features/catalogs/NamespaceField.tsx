import type { ReactNode } from 'react'
import type { Catalog } from '@/api/client'
import { Field } from '@/components/ui/Field'
import { Input } from '@/components/ui/Input'
import { PATH_PART, PathControl } from '@/components/ui/PathControl'
import { Select } from '@/components/ui/Select'
import { cn } from '@/lib/cn'

/** The catalog of a place to write to, in a `PathControl`. */
export function CatalogPart({
  catalogs,
  optional = false,
  value,
  onChange,
}: {
  catalogs: Catalog[]
  /** Offers none, whose value is ''. */
  optional?: boolean
  value: string
  onChange: (catalog: string) => void
}) {
  return (
    <Select
      aria-label="Catalog"
      className={PATH_PART}
      value={value}
      onValueChange={onChange}
      options={[
        ...(optional ? [{ value: '', label: 'None' }] : []),
        ...catalogs.map((c) => ({ value: c.sql_name, label: c.display_name })),
      ]}
    />
  )
}

/** The catalog and namespace a target writes tables to. With `optional` both or neither: the
 * namespace opens once a catalog is picked. */
export function NamespaceField({
  label = 'Catalog / Namespace',
  hint,
  error,
  optional = false,
  catalogs,
  catalog,
  namespace,
  onChange,
}: {
  label?: string
  hint: ReactNode
  error?: string | null
  optional?: boolean
  catalogs: Catalog[]
  catalog: string
  namespace: string
  onChange: (changed: { catalog?: string; namespace?: string }) => void
}) {
  return (
    <Field label={label} hint={hint} error={error} optional={optional}>
      <PathControl>
        <CatalogPart
          catalogs={catalogs}
          optional={optional}
          value={catalog}
          onChange={(next) => onChange({ catalog: next })}
        />
        <Input
          className={cn(PATH_PART, 'w-full')}
          required={!optional}
          disabled={optional && catalog === ''}
          pattern="[A-Za-z_][A-Za-z0-9_]*"
          title="Use letters, digits and underscores, and start with a letter."
          maxLength={63}
          autoComplete="off"
          spellCheck={false}
          value={namespace}
          onChange={(event) => onChange({ namespace: event.target.value })}
        />
      </PathControl>
    </Field>
  )
}
