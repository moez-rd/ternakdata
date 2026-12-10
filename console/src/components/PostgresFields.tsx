import type { PostgresSettings } from '../api/client'

const SSL_MODES: { value: PostgresSettings['sslmode']; label: string }[] = [
  { value: 'disable', label: 'disable: no TLS' },
  { value: 'allow', label: 'allow' },
  { value: 'prefer', label: 'prefer: TLS when the server offers it' },
  { value: 'require', label: 'require: TLS, certificate not checked' },
  { value: 'verify-ca', label: 'verify-ca' },
  { value: 'verify-full', label: 'verify-full: TLS, certificate and name checked' },
]

/** Where a PostgreSQL database is and who to log in as. The password has a field of its own. */
export function PostgresFields({
  settings,
  onChange,
}: {
  settings: PostgresSettings
  onChange: (settings: PostgresSettings) => void
}) {
  const set = (change: Partial<PostgresSettings>) => onChange({ ...settings, ...change })

  return (
    <>
      <label>
        Host
        <input
          required
          maxLength={255}
          value={settings.host}
          onChange={(event) => set({ host: event.target.value })}
        />
        <small className="text-muted">
          As the control plane and the runner reach it, for example <code>127.0.0.1</code> for
          the PostgreSQL in compose.
        </small>
      </label>
      <label>
        Port
        <input
          required
          type="number"
          min={1}
          max={65535}
          value={settings.port}
          onChange={(event) => set({ port: Number(event.target.value) })}
        />
      </label>
      <label>
        Database
        <input
          required
          maxLength={63}
          value={settings.database}
          onChange={(event) => set({ database: event.target.value })}
        />
      </label>
      <label>
        User
        <input
          required
          maxLength={63}
          autoComplete="off"
          value={settings.user}
          onChange={(event) => set({ user: event.target.value })}
        />
        <small className="text-muted">Best a user that may only read the tables to copy.</small>
      </label>
      <label>
        TLS (sslmode)
        <select
          value={settings.sslmode}
          onChange={(event) =>
            set({ sslmode: event.target.value as PostgresSettings['sslmode'] })
          }
        >
          {SSL_MODES.map((mode) => (
            <option key={mode.value} value={mode.value}>
              {mode.label}
            </option>
          ))}
        </select>
      </label>
    </>
  )
}
