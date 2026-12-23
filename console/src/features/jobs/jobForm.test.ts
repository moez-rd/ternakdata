import { describe, expect, test } from 'bun:test'
import type { Job } from '@/api/client'
import {
  draftOf,
  eachRunOf,
  hasProblems,
  newEachRun,
  planOf,
  problemsOf,
  requestOf,
  runRequestOf,
  updateOf,
  withType,
  type CodeValues,
  type JobFormValues,
} from './jobForm'

const CODE: CodeValues = {
  from: 'workspace',
  workspace: 'w1',
  file: 'sales/reports/daily.py',
  whole: false,
  url: '',
  ref: 'main',
  gitFile: '',
  token: '',
}

const VALUES: JobFormValues = {
  displayName: ' Daily report ',
  runs: 'script',
  code: CODE,
  parameters: [],
  runAs: 'a1',
  catalog: '',
  namespace: '',
  ingestion: 'i1',
  transformation: 't1',
  each: newEachRun(),
  triggers: [{ kind: 'schedule', cron: '0 2 * * *', timezone: 'Asia/Jakarta' }],
  retries: 2,
  retryDelay: 30,
}

const SHARED = {
  display_name: 'Daily report',
  enabled: true,
  retries: 2,
  retry_delay_seconds: 30,
  triggers: [{ kind: 'schedule', cron: '0 2 * * *', timezone: 'Asia/Jakarta' }],
}

const withCode = (code: Partial<CodeValues>) => ({ ...VALUES, code: { ...CODE, ...code } })

describe('the request for a Python file or notebook', () => {
  test('of a workspace publishes the folder of the file', () => {
    expect(requestOf(VALUES)).toEqual({
      ...SHARED,
      script: {
        code: { kind: 'workspace', workspace_id: 'w1', folder: 'sales/reports', main: 'daily.py' },
        run_as_id: 'a1',
        catalog: null,
        namespace: null,
      },
      parameters: [],
    } as never)
  })

  test('of a workspace publishes all of it when asked, or for a file at its top', () => {
    const code = { kind: 'workspace', workspace_id: 'w1', folder: '' }

    expect(requestOf(withCode({ whole: true })).script?.code).toEqual({
      ...code,
      main: 'sales/reports/daily.py',
    } as never)
    expect(requestOf(withCode({ file: 'check.ipynb' })).script?.code).toEqual({
      ...code,
      main: 'check.ipynb',
    } as never)
  })

  test('from Git names the repository, and sends a token only when there is one', () => {
    const git = withCode({
      from: 'git',
      url: ' https://github.com/team/reports.git ',
      ref: 'v2',
      gitFile: 'reports/daily.ipynb',
    })
    const { script } = requestOf(git)

    expect(script?.code).toEqual({
      kind: 'git',
      url: 'https://github.com/team/reports.git',
      ref: 'v2',
      main: 'reports/daily.ipynb',
    })
    expect(script?.code_secret).toBeNull()
    expect(
      requestOf({ ...git, code: { ...git.code, token: 'example' } }).script?.code_secret,
    ).toBe('example')
  })

  test('keeps the token of Git out of a job with workspace code', () => {
    expect(JSON.stringify(requestOf(withCode({ token: 'example' })))).not.toContain('example')
  })

  test('gives each parameter a value of its type', () => {
    const parameters: JobFormValues['parameters'] = [
      { name: 'region', type: 'string', value: '7' },
      { name: 'days', type: 'integer', value: '7' },
      { name: 'share', type: 'number', value: '0.5' },
      { name: 'dry', type: 'boolean', value: 'false' },
      { name: 'day', type: 'date', value: '2026-12-31' },
    ]

    expect(requestOf({ ...VALUES, parameters }).parameters).toEqual([
      { name: 'region', type: 'string', value: '7' },
      { name: 'days', type: 'integer', value: 7 },
      { name: 'share', type: 'number', value: 0.5 },
      { name: 'dry', type: 'boolean', value: false },
      { name: 'day', type: 'date', value: '2026-12-31' },
    ])
  })

  test('names the default catalog and namespace together, or neither', () => {
    expect(requestOf({ ...VALUES, catalog: 'mart', namespace: 'sales' }).script).toMatchObject({
      catalog: 'mart',
      namespace: 'sales',
    })
    expect(requestOf({ ...VALUES, namespace: 'sales' }).script).toMatchObject({
      catalog: null,
      namespace: null,
    })
  })
})

test('the request for an ingestion has its tables and nothing of the code', () => {
  const each = { ...VALUES.each, tables: ['orders'], fullRefresh: true }

  expect(requestOf({ ...VALUES, runs: 'ingestion', each })).toEqual({
    ...SHARED,
    target: { kind: 'ingestion', id: 'i1' },
    parameters: { tables: ['orders'], full_refresh: true },
  } as never)
})

describe('the request for a transformation', () => {
  const values: JobFormValues = {
    ...VALUES,
    runs: 'transformation',
    each: {
      ...VALUES.each,
      select: ' fct_sales+  tag:daily ',
      fullRefresh: true,
      values: { day: '2026-12-31' },
    },
  }

  test('of dbt has its command, and no full refresh for test', () => {
    expect(requestOf(values, 'dbt')).toMatchObject({
      target: { kind: 'transformation', id: 't1' },
      parameters: {
        command: 'build',
        select: ['fct_sales+', 'tag:daily'],
        exclude: [],
        full_refresh: true,
      },
    })
    const tested = { ...values, each: { ...values.each, command: 'test' as const } }
    expect(requestOf(tested, 'dbt').parameters).toMatchObject({ full_refresh: false })
  })

  test('of Python has its parameter values', () => {
    expect(requestOf(values, 'python').parameters).toEqual({
      parameters: { day: '2026-12-31' },
    })
  })
})

test('a run after another names its target', () => {
  const triggers: JobFormValues['triggers'] = [{ kind: 'after', target: 'script:j1' }]

  expect(requestOf({ ...VALUES, triggers }).triggers).toEqual([
    { kind: 'after', target: { kind: 'script', id: 'j1' } },
  ])
})

describe('what is wrong with the form', () => {
  test('nothing, when all is filled in', () => {
    expect(hasProblems(problemsOf(VALUES))).toBe(false)
    expect(hasProblems(problemsOf({ ...VALUES, runs: 'ingestion' }))).toBe(false)
  })

  test('is said by field', () => {
    const empty = { ...withCode({ file: '' }), displayName: ' ', runAs: '', catalog: 'mart' }

    expect(problemsOf(empty)).toEqual({
      displayName: 'Enter a display name.',
      file: 'Pick the file to run.',
      runAs: 'Pick a service account.',
      namespace: 'Enter a namespace.',
      parameters: [],
    })
  })

  test('counts only the fields that show', () => {
    const git = withCode({ from: 'git', file: '' })
    expect(hasProblems(problemsOf(git))).toBe(false)

    const ingestion: JobFormValues = {
      ...VALUES,
      runs: 'ingestion',
      runAs: '',
      parameters: [{ name: '', type: 'date', value: '' }],
    }
    expect(hasProblems(problemsOf(ingestion))).toBe(false)
  })

  test('names a target or tables that are missing', () => {
    const each = { ...VALUES.each, tables: [] }

    expect(problemsOf({ ...VALUES, runs: 'ingestion', each }).tables).toBe(
      'Pick at least one table.',
    )
    expect(problemsOf({ ...VALUES, runs: 'transformation', transformation: '' }).target).toBe(
      'Pick a transformation.',
    )
  })

  test('says which parameter has a wrong name or value', () => {
    const { parameters } = problemsOf({
      ...VALUES,
      parameters: [
        { name: 'day', type: 'date', value: '' },
        { name: 'day', type: 'integer', value: '1.5' },
        { name: '2nd', type: 'number', value: '' },
        { name: 'note', type: 'string', value: '' },
      ],
    })

    expect(parameters).toEqual([
      { name: undefined, value: 'Pick a date.' },
      { name: 'Another parameter has this name.', value: 'Enter a whole number.' },
      {
        name: 'Use small letters, digits and _, and do not start with a digit.',
        value: 'Enter a number, as in 12.5.',
      },
      { name: undefined, value: undefined },
    ])
  })
})

test('a parameter keeps its value under another type only when that takes it', () => {
  const days = { name: 'days', type: 'string', value: '7' } as const

  expect(withType(days, 'integer').value).toBe('7')
  expect(withType(days, 'date').value).toBe('')
  expect(withType(days, 'boolean').value).toBe('false')
  expect(withType({ ...days, type: 'boolean', value: 'true' }, 'string').value).toBe('')
})

describe('the settings of a saved job', () => {
  const job = {
    parameters: { command: 'run', select: ['a', 'b'], exclude: [], full_refresh: false },
    enabled: false,
    retries: 1,
    retry_delay_seconds: 60,
    triggers: [
      { kind: 'schedule', cron: '@daily', timezone: 'UTC', next_run_at: null, target: null },
      { kind: 'after', target: { kind: 'ingestion', id: 'i1', display_name: 'Shop' } },
    ],
  } as unknown as Job
  const plan = { ...planOf(job), enabled: job.enabled }

  test('are sent back unchanged', () => {
    expect(updateOf(plan, eachRunOf(job), 'dbt')).toEqual({
      parameters: job.parameters,
      enabled: false,
      retries: 1,
      retry_delay_seconds: 60,
      triggers: [
        { kind: 'schedule', cron: '@daily', timezone: 'UTC' },
        { kind: 'after', target: { kind: 'ingestion', id: 'i1' } },
      ],
    } as never)
  })

  test("leave out the parameters of a job with its own file, which have another form", () => {
    expect(updateOf(plan, newEachRun(), null)).not.toHaveProperty('parameters')
  })
})

test('a run with other values keeps the type of each parameter', () => {
  const drafts = [
    draftOf({ name: 'days', type: 'integer', value: 7 }),
    draftOf({ name: 'full', type: 'boolean', value: false }),
    draftOf({ name: 'region', type: 'string', value: 'all' }),
  ]
  expect(drafts.map(({ value }) => value)).toEqual(['7', 'false', 'all'])

  const changed = drafts.map((draft) => (draft.name === 'days' ? { ...draft, value: '30' } : draft))
  expect(runRequestOf(changed)).toEqual({ parameters: { days: 30, full: false, region: 'all' } })
})
