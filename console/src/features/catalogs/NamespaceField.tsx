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
  value,
  onChange,
}: {
  catalogs: Catalog[]
  value: string
  onChange: (catalog: string) => void
}) {
  return (
    <Select
      aria-label="Catalog"
      className={PATH_PART}
      value={value}
      onValueChange={onChange}
      options={catalogs.map((c) => ({ value: c.sql_name, label: c.display_name }))}
    />
  )
}

/** The catalog and namespace a target writes tables to. */
export function NamespaceField({
  label = 'Catalog / Namespace',
  hint,
  catalogs,
  catalog,
  namespace,
  onChange,
}: {
  label?: string
  hint: ReactNode
  catalogs: Catalog[]
  catalog: string
  namespace: string
  onChange: (changed: { catalog?: string; namespace?: string }) => void
}) {
  return (
    <Field label={label} hint={hint}>
      <PathControl>
        <CatalogPart
          catalogs={catalogs}
          value={catalog}
          onChange={(next) => onChange({ catalog: next })}
        />
        <Input
          className={cn(PATH_PART, 'w-full')}
          required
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
