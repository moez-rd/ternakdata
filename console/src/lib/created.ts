/** Search param set when navigating to a newly created resource so its page shows a banner. */
export type CreatedSearch = { created?: true }

export function createdSearch(search: Record<string, unknown>): CreatedSearch {
  return search.created === true || search.created === 'true' ? { created: true } : {}
}
