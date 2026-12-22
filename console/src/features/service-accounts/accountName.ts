import type { RunAs, ServiceAccountRef } from '@/api/client'

/**
 * The control plane's NAME_PATTERN for service accounts. Hyphen escaped for the `v` flag of
 * the pattern attribute.
 */
export const ACCOUNT_NAME_PATTERN = '[a-z][a-z0-9\\-]{1,38}[a-z0-9]'

/** What the pattern takes, in words. */
export const ACCOUNT_NAME_RULE =
  '3 to 40 lowercase letters, digits or hyphens. Starts with a letter and does not end with a hyphen.'

/** How a service account is shown in `project`: one of another project as "Sales / etl", as
 * names are unique only within a project. */
export function accountLabel(account: ServiceAccountRef, project: string): string {
  return account.project.id === project
    ? account.name
    : `${account.project.display_name} / ${account.name}`
}

/** A run-as account by name, in a list or a summary. */
export function runAsText(account: Pick<RunAs, 'name' | 'enabled'>): string {
  return account.enabled ? account.name : `${account.name} (disabled)`
}
