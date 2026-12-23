import type { Catalog, Grant } from '@/api/client'

export const RECEIVER_LABELS: Record<Grant['receiver']['kind'], string> = {
  all_people: 'All people',
}

export const ACCESS_LABELS: Record<Grant['access'], string> = {
  read: 'Read',
  write: 'Write',
}

/** The catalogs all people have no grant on yet, by display name. */
export function closedCatalogs(catalogs: Catalog[], grants: Grant[]): Catalog[] {
  const open = new Set(
    grants
      .filter((grant) => grant.receiver.kind === 'all_people')
      .map((grant) => grant.object.catalog),
  )
  return catalogs
    .filter((catalog) => !open.has(catalog.sql_name))
    .sort((a, b) => a.display_name.localeCompare(b.display_name))
}
