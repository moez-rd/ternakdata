/**
 * The control plane's SLUG_PATTERN, for projects, connections, ingestions and service
 * account names (catalogs have their own, with underscores). Hyphen escaped for the `v`
 * flag of the pattern attribute.
 */
export const SLUG_PATTERN = '[a-z][a-z0-9\\-]{1,38}[a-z0-9]'

/** Suggests a slug from the display name: "Sales Team 2" becomes "sales-team-2". */
export function slugify(name: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^[^a-z]+/, '')
    .slice(0, 40)
    .replace(/-+$/, '')
}
