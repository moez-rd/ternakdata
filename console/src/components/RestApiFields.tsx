import type { RestApiSettings, RestAuth } from '../api/client'
import { KeyValueFields } from './KeyValueFields'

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

/** Where a REST API is and how to sign in to it. The secret has a field of its own. */
export function RestApiFields({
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
        <select
          value={auth.type}
          onChange={(event) => set({ auth: newAuth(event.target.value as RestAuth['type']) })}
        >
          {AUTH_TYPES.map((type) => (
            <option key={type.value} value={type.value}>
              {type.label}
            </option>
          ))}
        </select>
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
            <select
              value={auth.location}
              onChange={(event) => setAuth({ location: event.target.value as 'header' | 'query' })}
            >
              <option value="header">a header</option>
              <option value="query">the query string</option>
            </select>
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
