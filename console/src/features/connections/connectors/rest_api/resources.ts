import type { Paginator, RestResource } from '@/api/client'

/** A resource as the form starts it: the whole endpoint, every run. */
export function newResource(): RestResource {
  return {
    name: '',
    path: '',
    params: {},
    data_selector: null,
    paginator: { type: 'auto' },
    mode: 'replace',
    primary_key: [],
    cursor: null,
    max_nesting: 1,
  }
}

/** The parent of a child resource: "orders" for orders/{orders.id}/items. */
export function parentOf(resource: RestResource): string | null {
  return /\{([A-Za-z_][A-Za-z0-9_]*)\.[^{}]+\}/.exec(resource.path)?.[1] ?? null
}

/** Why the runner would refuse this resource, or null. The API checks the same and more. */
export function resourceProblem(resource: RestResource, all: RestResource[]): string | null {
  if (all.filter((other) => other.name === resource.name).length > 1) {
    return 'another resource has this name'
  }
  if (resource.mode === 'merge' && resource.primary_key.length === 0) {
    return 'merge needs a primary key'
  }
  const parent = parentOf(resource)
  if (parent !== null) {
    const found = all.find((other) => other.name === parent)
    if (!found || found === resource || parentOf(found) !== null) {
      return `${parent} is not a top-level resource of this ingestion`
    }
  }
  return null
}

/** A paginator of `type`, with the API's defaults. */
export function newPaginator(type: Paginator['type']): Paginator {
  switch (type) {
    case 'json_link':
      return { type, next_url_path: 'next' }
    case 'offset':
      return { type, limit: 100, offset_param: 'offset', limit_param: 'limit', total_path: null }
    case 'page_number':
      return { type, page_param: 'page', base_page: 1, total_path: null }
    case 'cursor':
      return { type, cursor_path: 'cursors.next', cursor_param: 'cursor' }
    default:
      return { type }
  }
}
