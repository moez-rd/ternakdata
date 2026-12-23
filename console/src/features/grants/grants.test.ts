import { describe, expect, test } from 'bun:test'
import type { Catalog, Grant } from '@/api/client'
import { closedCatalogs } from './grants'

const catalog = (sql_name: string, display_name = sql_name) =>
  ({ sql_name, display_name }) as Catalog

const grant = (name: string) =>
  ({ receiver: { kind: 'all_people' }, object: { catalog: name }, access: 'read' }) as Grant

describe('closedCatalogs', () => {
  test('leaves out the catalogs all people have a grant on', () => {
    const catalogs = [catalog('prod'), catalog('payroll'), catalog('lab')]

    expect(closedCatalogs(catalogs, [grant('prod'), grant('lab')])).toEqual([catalog('payroll')])
    expect(closedCatalogs(catalogs, catalogs.map((each) => grant(each.sql_name)))).toEqual([])
  })

  test('sorts them by display name, and keeps the list it is given', () => {
    const catalogs = [catalog('a', 'Sales'), catalog('b', 'finance'), catalog('c', 'Payroll')]
    const given = [...catalogs]

    expect(closedCatalogs(catalogs, []).map((each) => each.display_name)).toEqual([
      'finance',
      'Payroll',
      'Sales',
    ])
    expect(catalogs).toEqual(given)
  })
})
