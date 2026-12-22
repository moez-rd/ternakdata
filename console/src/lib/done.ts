/** Search params that make an object's page say what was just done: it was created, or its
 * edit page saved it. */
export type DoneSearch = { created?: true; saved?: true }

export function doneSearch(search: Record<string, unknown>): DoneSearch {
  const is = (value: unknown) => value === true || value === 'true'
  return { ...(is(search.created) && { created: true }), ...(is(search.saved) && { saved: true }) }
}
