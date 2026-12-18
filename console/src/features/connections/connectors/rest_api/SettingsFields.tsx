import type { RestApiSettings, RestAuth } from '@/api/client'
import { SecretField } from '@/components/SecretField'
import { KeyValueFields } from '@/components/KeyValueFields'
import type { SettingsFieldsProps } from '@/features/connections/connectors/types'
import { Select } from '@/components/ui/Select'

const AUTH_TYPES: { value: RestAuth['type']; label: string }[] = [
  { value: 'none', label: 'None' },
  { value: 'bearer', label: 'Bearer token' },
  { value: 'api_key', label: 'API key' },
  { value: 'basic', label: 'HTTP basic' },
  { value: 'oauth2_client_credentials', label: 'OAuth2 client credentials' },
]

function newAuth(type: RestAuth['type']): RestAuth {
  switch (type) {
    case 'api_key':
      return { type, name: 'X-API-Key', location: 'header' }
    case 'basic':
      return { type, username: '' }
    case 'oauth2_client_credentials':
      return { type, token_url: '', client_id: '', scope: null }
    default:
      return { type }
  }
}

/** The scheme and host (with port) of a URL, or the URL itself while it is not one yet. */
function origin(url: string): string {
  try {
    const parsed = new URL(url)
    return `${parsed.protocol}//${parsed.host}`
  } catch {
    return url
  }
}

function tokenUrl(settings: RestApiSettings): string | null {
  return settings.auth?.type === 'oauth2_client_credentials' ? settings.auth.token_url : null
}

/** Whether the secret saved with `saved` may still be sent with `current`. */
function keepsSecret(current: RestApiSettings, saved: RestApiSettings): boolean {
  return (
    (current.auth?.type ?? 'none') === (saved.auth?.type ?? 'none') &&
    origin(current.base_url) === origin(saved.base_url) &&
    tokenUrl(current) === tokenUrl(saved)
  )
}

/** What a REST API connection's secret is, for each way to sign in. */
const SECRET_LABELS: Record<RestAuth['type'], string> = {
  none: 'Secret',
  bearer: 'Token',
  api_key: 'API key',
  basic: 'Password',
  oauth2_client_credentials: 'Client secret',
}

/** A REST API connection's settings, and the secret its way to sign in takes. */
export function RestApiSettingsFields({
  settings,
  onChange,
  secret,
  onSecretChange,
  saved,
}: SettingsFieldsProps) {
  const current = settings as RestApiSettings
  const authType = current.auth?.type ?? 'none'
  // The saved secret goes only where it was given for: the same way to sign in, the same
  // API server and token URL. Otherwise it is asked again, as the API does.
  const needsSecret =
    authType !== 'none' && (saved === null || !keepsSecret(current, saved as RestApiSettings))
  const label = SECRET_LABELS[authType]

  return (
    <>
      <RestApiFields
        settings={current}
        onChange={(next) => {
          if ((next.auth?.type ?? 'none') === 'none') {
            onSecretChange('')
          }
          onChange(next)
        }}
      />
      {authType !== 'none' && (
        <SecretField
          label={needsSecret ? label : `New ${label.toLowerCase()}`}
          required={needsSecret}
          value={secret}
          onChange={onSecretChange}
          hint={
            needsSecret
              ? 'Stored encrypted. It is never shown again; you can replace it later.'
              : 'Leave empty to keep the saved one.'
          }
        />
      )}
    </>
  )
}

/** Where a REST API is and how to sign in to it. */
function RestApiFields({
  settings,
  onChange,
}: {
  settings: RestApiSettings
  onChange: (settings: RestApiSettings) => void
}) {
  const set = (change: Partial<RestApiSettings>) => onChange({ ...settings, ...change })
  const auth = settings.auth ?? { type: 'none' }
  const setAuth = (change: Partial<RestAuth>) => set({ auth: { ...auth, ...change } as RestAuth })

  return (
    <>
      <label>
        Base URL
        <input
          required
          type="url"
          pattern="https?://.+"
          maxLength={500}
          placeholder="https://api.example.com/v1"
          value={settings.base_url}
          onChange={(event) => set({ base_url: event.target.value })}
        />
        <small className="text-muted">Resource paths go under it.</small>
      </label>
      <label>
        Sign in with
        <Select
          value={auth.type}
          onValueChange={(type) => set({ auth: newAuth(type) })}
          options={AUTH_TYPES}
        />
      </label>
      {auth.type === 'api_key' && (
        <>
          <label>
            Key name
            <input
              required
              maxLength={100}
              value={auth.name}
              onChange={(event) => setAuth({ name: event.target.value })}
            />
          </label>
          <label>
            Sent in
            <Select
              value={auth.location}
              onValueChange={(location) => setAuth({ location })}
              options={[
                { value: 'header', label: 'a header' },
                { value: 'query', label: 'the query string' },
              ]}
            />
          </label>
        </>
      )}
      {auth.type === 'basic' && (
        <label>
          User name
          <input
            required
            maxLength={200}
            autoComplete="off"
            value={auth.username}
            onChange={(event) => setAuth({ username: event.target.value })}
          />
        </label>
      )}
      {auth.type === 'oauth2_client_credentials' && (
        <>
          <label>
            Token URL
            <input
              required
              type="url"
              maxLength={500}
              value={auth.token_url}
              onChange={(event) => setAuth({ token_url: event.target.value })}
            />
          </label>
          <label>
            Client ID
            <input
              required
              maxLength={200}
              autoComplete="off"
              value={auth.client_id}
              onChange={(event) => setAuth({ client_id: event.target.value })}
            />
          </label>
          <label>
            Scope
            <input
              maxLength={500}
              value={auth.scope ?? ''}
              onChange={(event) => setAuth({ scope: event.target.value || null })}
            />
          </label>
        </>
      )}
      <KeyValueFields
        legend="Headers"
        value={settings.headers}
        onChange={(headers) => set({ headers })}
        hint="Sent with every request, such as Accept. Not for secrets: they are stored in plain text."
      />
      <label>
        Check path
        <input
          maxLength={500}
          placeholder="me"
          value={settings.check_path ?? ''}
          onChange={(event) => set({ check_path: event.target.value || null })}
        />
        <small className="text-muted">
          Called by Test connection, which expects 2xx. Without it, the test only reaches the host
          and signs in.
        </small>
      </label>
    </>
  )
}
