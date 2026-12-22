import { describe, expect, test } from 'bun:test'
import type { SharedCollection } from '@/api/client'
import { collectionNames, sharedEndpoints, tableOf } from './endpoints'

const project = { id: '000000000001', display_name: 'Sales' }
const orders = { id: '00000000000a', display_name: 'Orders', description: '', parameters: [], max_rows: 10 }
const stock = { ...orders, id: '00000000000b', display_name: 'Stock' }

function collection(
  name: string,
  endpoints: SharedCollection['endpoints'],
  protocols: SharedCollection['protocols'] = ['http'],
): SharedCollection {
  return { project, id: name, display_name: name, description: '', protocols, endpoints }
}

test('tableOf keeps the order of the columns, not of the keys', () => {
  const columns = ['total', '1', 'id'].map((name) => ({ name, type: 'string' }))
  const rows = [{ '1': 'b', id: 'c', total: 'a' }, { '1': null, id: 'f', total: 'd' }]
  expect(tableOf({ columns, rows, truncated: true })).toEqual({
    columns,
    rows: [['a', 'b', 'c'], ['d', null, 'f']],
    truncated: true,
  })
})

describe('sharedEndpoints', () => {
  test('shows an endpoint once, with every collection that gives it', () => {
    const shared = sharedEndpoints([
      collection('Finance', [orders]),
      collection('Partners', [orders, stock]),
    ])

    expect(shared.map((each) => [each.endpoint.id, collectionNames(each.collections)])).toEqual([
      [orders.id, 'Finance and Partners'],
      [stock.id, 'Partners'],
    ])
  })

  test('one collection that enables HTTP is enough to call it', () => {
    const shared = sharedEndpoints([
      collection('Closed', [orders, stock], []),
      collection('Partners', [orders]),
    ])

    expect(shared.map((each) => each.callable)).toEqual([true, false])
  })
})
