import { describe, expect, test } from 'bun:test'
import { ACCOUNT_NAME_PATTERN, accountLabel } from './accountName'

const ETL = {
  id: 'a911c82a5bd9',
  name: 'etl',
  project: { id: 'b11c2f189d25', display_name: 'Sales' },
}

describe('the label of a service account', () => {
  test('is its name in its own project', () => {
    expect(accountLabel(ETL, 'b11c2f189d25')).toBe('etl')
  })

  test('starts with its project elsewhere', () => {
    expect(accountLabel(ETL, 'c0ffee000000')).toBe('Sales / etl')
  })
})

test('the name pattern takes what the control plane takes', () => {
  const pattern = new RegExp(`^(?:${ACCOUNT_NAME_PATTERN})$`, 'v')
  for (const name of ['etl', 'finance-dashboard', 'a'.repeat(40)]) {
    expect(pattern.test(name)).toBe(true)
  }
  for (const name of ['ab', 'Etl', 'finance_bi', '-etl', 'etl-', '1etl', 'a'.repeat(41)]) {
    expect(pattern.test(name)).toBe(false)
  }
})
