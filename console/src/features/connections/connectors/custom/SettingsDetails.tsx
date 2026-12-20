import type { Values } from '@/lib/jsonSchema'

type CustomSettings = { values?: { name: string; value: string }[]; has_secret?: boolean }

/** A custom connection's settings, as `dt` and `dd` pairs of a Details list: each value by
 * name, as the code gets it. */
export function CustomSettingsDetails({ settings: values }: { settings: Values }) {
  const settings = values as CustomSettings
  const named = settings.values ?? []
  return (
    <>
      <dt>Values</dt>
      <dd>
        {named.length === 0 ? (
          <span className="text-muted">None</span>
        ) : (
          <ul className="m-0 list-none p-0">
            {named.map((value) => (
              <li key={value.name}>
                <code>{value.name}</code> = <code className="wrap-anywhere">{value.value}</code>
              </li>
            ))}
          </ul>
        )}
      </dd>
      <dt>Secret</dt>
      <dd>{settings.has_secret === false ? 'None' : 'Kept, write-only'}</dd>
    </>
  )
}
