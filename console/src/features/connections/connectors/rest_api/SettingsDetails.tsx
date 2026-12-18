import type { RestApiSettings } from '@/api/client'
import type { Values } from '@/lib/jsonSchema'

const AUTH_NAMES = {
  none: 'none',
  bearer: 'bearer token',
  api_key: 'API key',
  basic: 'HTTP basic',
  oauth2_client_credentials: 'OAuth2 client credentials',
}

/** A REST API connection's settings, as `dt` and `dd` pairs of a Details list. */
export function RestApiSettingsDetails({ settings: values }: { settings: Values }) {
  const settings = values as RestApiSettings
  const auth = settings.auth ?? { type: 'none' }
  const headers = Object.keys(settings.headers ?? {})

  return (
    <>
      <dt>Base URL</dt>
      <dd>
        <code>{settings.base_url}</code>
      </dd>
      <dt>Sign in</dt>
      <dd>
        {AUTH_NAMES[auth.type]}
        {auth.type === 'api_key' && (
          <>
            {' '}
            <code>{auth.name}</code> in the {auth.location}
          </>
        )}
        {auth.type === 'basic' && (
          <>
            {' '}
            as <code>{auth.username}</code>
          </>
        )}
        {auth.type === 'oauth2_client_credentials' && (
          <>
            {' '}
            as <code>{auth.client_id}</code> from <code>{auth.token_url}</code>
          </>
        )}
      </dd>
      <dt>Headers</dt>
      <dd>{headers.length > 0 ? <code>{headers.join(', ')}</code> : '—'}</dd>
      <dt>Check path</dt>
      <dd>{settings.check_path ? <code>{settings.check_path}</code> : '—'}</dd>
    </>
  )
}
