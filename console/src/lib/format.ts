import type { Connection, PostgresSettings } from '@/api/client'

const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })

export function formatDateTime(iso: string): string {
  return dateTime.format(new Date(iso))
}

/** "host:port/database", as people write a database's address. */
export function formatDatabase(settings: PostgresSettings): string {
  return `${settings.host}:${settings.port}/${settings.database}`
}

/** Where a connection reads from: a database, or a REST API's base URL. */
export function formatSource(connection: Connection): string {
  switch (connection.kind) {
    case 'postgres':
      return formatDatabase(connection.settings)
    case 'rest_api':
      return connection.settings.base_url
  }
}

/** How long from one time to another, as "45 s" or "3 min 5 s". */
export function formatDuration(fromIso: string, toIso: string): string {
  const seconds = Math.max(0, Math.round((Date.parse(toIso) - Date.parse(fromIso)) / 1000))
  if (seconds < 60) {
    return `${seconds} s`
  }
  return `${Math.floor(seconds / 60)} min ${seconds % 60} s`
}
