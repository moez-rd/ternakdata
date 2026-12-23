import type { IconName } from '@/components/Icon'

/** info: worth knowing or a step to take first; ok: done; warn: needs a look; fail: went wrong. */
export type Tone = 'info' | 'ok' | 'warn' | 'fail'

/** What a tone looks like in a Banner and in a toast: its background, its icon and the icon's color. */
export const TONES: Record<Tone, { box: string; icon: IconName; mark: string }> = {
  info: { box: 'bg-info-bg', icon: 'info', mark: 'text-info' },
  ok: { box: 'bg-ok-bg', icon: 'success', mark: 'text-ok' },
  warn: { box: 'bg-warn-bg', icon: 'warning', mark: 'text-warn' },
  fail: { box: 'bg-fail-bg', icon: 'error', mark: 'text-fail' },
}
