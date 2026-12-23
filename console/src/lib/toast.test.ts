import { describe, expect, test } from 'bun:test'
import { createToasts, type ToastMessage } from './toast'

function added(message: ToastMessage) {
  const toasts = createToasts()
  const events: { options: unknown }[] = []
  toasts.manager[' subscribe']((event) => events.push(event))
  toasts.add(message)
  return events[0]?.options
}

describe('toast', () => {
  test('is ok by default and goes after 5 seconds', () => {
    expect(added({ title: 'Saved.' })).toMatchObject({ type: 'ok', timeout: 5000, priority: 'low' })
  })

  test('info stays 8 seconds', () => {
    expect(added({ type: 'info', title: 'Started.' })).toMatchObject({
      timeout: 8000,
      priority: 'low',
    })
  })

  test('an error stays until dismissed and is announced at once', () => {
    expect(added({ type: 'error', title: 'Failed.' })).toMatchObject({
      timeout: 0,
      priority: 'high',
    })
  })
})
