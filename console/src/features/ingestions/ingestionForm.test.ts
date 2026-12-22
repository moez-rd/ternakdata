import { describe, expect, test } from 'bun:test'
import type { Ingestion } from '../../api/client'
import { itemsByMode, placeOf, requestOf, valuesOf } from './ingestionForm'

const INGESTION: Ingestion = {
  id: 'a911c82a5bd9',
  display_name: 'Shop DB',
  connection: { id: 'b11c2f189d25', display_name: 'Shop DB' },
  source: {
    kind: 'postgres',
    db_schema: 'public',
    tables: [{ name: 'orders', mode: 'merge', primary_key: ['id'], cursor: 'updated_at' }],
  },
  tables: ['orders'],
  published_version: null,
  catalog: 'raw',
  namespace: 'shop',
  volume: null,
  folder: '',
  run_as: { id: '9a2342696cb8', name: 'etl', enabled: true },
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
}

function roundTrip(ingestion: Ingestion, files = false) {
  const values = valuesOf(ingestion)
  return requestOf(
    { ...values, displayName: values.displayName ?? '', namespace: values.namespace ?? '' },
    ingestion.source.kind,
    files,
  )
}

describe('an ingestion opened and saved unchanged', () => {
  test('keeps its connection, source, place and account', () => {
    expect(roundTrip(INGESTION)).toEqual({
      display_name: 'Shop DB',
      connection_id: 'b11c2f189d25',
      source: INGESTION.source,
      catalog: 'raw',
      namespace: 'shop',
      volume: null,
      folder: '',
      run_as_id: '9a2342696cb8',
    })
  })

  test('keeps the volume it reads, and no connection', () => {
    const source = {
      kind: 'volume' as const,
      volume: 'raw.landing.files',
      tables: [
        { name: 'sales', path: '', glob: '**', format: 'csv' as const, mode: 'append' as const, primary_key: [] },
      ],
    }
    const request = roundTrip({ ...INGESTION, connection: null, source })
    expect(request.connection_id).toBeNull()
    expect(request.source).toEqual(source)
  })

  test('keeps the volume and folder it copies files into', () => {
    const request = roundTrip({ ...INGESTION, volume: 'files', folder: 'landing/shop/' }, true)
    expect(request).toMatchObject({ namespace: 'shop', volume: 'files', folder: 'landing/shop' })
    expect(placeOf(request)).toBe('volume://raw/shop/files/landing/shop/')
  })

  test('keeps Python code without a connection', () => {
    const source = {
      kind: 'python' as const,
      workspace_id: 'c0ffee123456',
      folder: 'ingest',
      main: 'shop.py',
      function: 'shop',
    }
    const request = roundTrip({ ...INGESTION, connection: null, source })
    expect(request.connection_id).toBeNull()
    expect(request.source).toEqual(source)
    expect(placeOf(request)).toBe('raw.shop')
  })
})

test('items are grouped by how they are copied', () => {
  expect(
    itemsByMode([
      { name: 'products', mode: 'replace' },
      { name: 'orders', mode: 'merge' },
      { name: 'customers', mode: 'merge' },
    ]),
  ).toEqual([
    { label: 'Merged by key', names: ['orders', 'customers'] },
    { label: 'Copied whole', names: ['products'] },
  ])
  expect(itemsByMode([{ name: 'invoices' }])).toEqual([{ label: 'Copied', names: ['invoices'] }])
})
