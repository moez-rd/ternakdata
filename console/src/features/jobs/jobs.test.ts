import { expect, test } from 'bun:test'
import type { JobTrigger } from '@/api/client'
import { describeTrigger, toJobUpdate, type JobValues } from './jobs'

test('describeTrigger names a script by its job', () => {
  const after = (kind: 'ingestion' | 'script') =>
    ({ kind: 'after', target: { kind, id: 'a', display_name: 'Daily' } }) as JobTrigger

  expect(describeTrigger(after('ingestion'))).toBe('after ingestion Daily')
  expect(describeTrigger(after('script'))).toBe('after job Daily')
})

test("toJobUpdate leaves out a script's parameters, which the API refuses", () => {
  const values: JobValues = {
    display_name: '',
    target: 'script:a',
    parameters: undefined,
    retries: 1,
    retry_delay_seconds: 60,
    enabled: true,
    triggers: [],
  }

  expect(JSON.parse(JSON.stringify(toJobUpdate(values)))).toEqual({
    retries: 1,
    retry_delay_seconds: 60,
    enabled: true,
    triggers: [],
  })
})
