import { expect, test } from 'bun:test'
import type { Job, JobTrigger } from '@/api/client'
import { describeTrigger, eachRunText, jobsAfter, whatRuns } from './jobs'

test('describeTrigger names a job by its name when it runs a file of its own', () => {
  const after = (kind: 'ingestion' | 'script') =>
    ({ kind: 'after', target: { kind, id: 'a', display_name: 'Daily' } }) as JobTrigger

  expect(describeTrigger(after('ingestion'))).toBe('after ingestion Daily')
  expect(describeTrigger(after('script'))).toBe('after job Daily')
})

test('whatRuns names the kind, and the file or the target', () => {
  const file = (main: string) =>
    ({ script: { code: { main } }, target: { kind: 'script', display_name: 'Daily' } }) as Job
  const target = (kind: 'ingestion' | 'transformation') =>
    ({ script: null, target: { kind, display_name: 'Shop orders' } }) as Job

  expect(whatRuns(file('reports/daily.ipynb'))).toEqual({
    icon: 'notebook',
    kind: 'Notebook',
    name: 'daily.ipynb',
  })
  expect(whatRuns(file('daily.py'))).toMatchObject({ kind: 'Python file', name: 'daily.py' })
  expect(whatRuns(target('ingestion'))).toMatchObject({ kind: 'Ingestion', name: 'Shop orders' })
  expect(whatRuns(target('transformation'))).toMatchObject({ kind: 'Transformation' })
})

test('eachRunText says what a run of an ingestion or a transformation does', () => {
  const text = (kind: string, parameters: object) =>
    eachRunText({ target: { kind }, parameters } as unknown as Job)

  expect(text('ingestion', { tables: null, full_refresh: false })).toBe('All its tables')
  expect(text('ingestion', { tables: null, full_refresh: true })).toBe(
    'All its tables · full refresh',
  )
  expect(text('ingestion', { tables: ['orders'], full_refresh: true })).toBe(
    'orders · full refresh',
  )
  expect(text('transformation', { command: 'build' })).toBe('dbt build')
  expect(text('transformation', { parameters: {} })).toBe('Its code as it is')
})

test('jobsAfter finds the jobs that run after a job with its own file', () => {
  const job = (id: string, after?: { kind: string; id: string }) =>
    ({
      id,
      script: {},
      triggers: [{ kind: 'schedule', target: null }, ...(after ? [{ kind: 'after', target: after }] : [])],
    }) as unknown as Job
  const daily = job('daily')
  const jobs = [
    daily,
    job('next', { kind: 'script', id: 'daily' }),
    job('other', { kind: 'script', id: 'next' }),
    // Another kind of target may have the same id.
    job('same', { kind: 'ingestion', id: 'daily' }),
  ]

  expect(jobsAfter(daily, jobs).map(({ id }) => id)).toEqual(['next'])
  expect(jobsAfter({ ...daily, script: null }, jobs)).toEqual([])
})
