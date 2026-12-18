import { DocsContainer, type DocsContainerProps } from '@storybook/addon-docs/blocks'
import type { PropsWithChildren } from 'react'
import { useSyncExternalStore } from 'react'
import { create } from 'storybook/theming'

// Docs pages are drawn by Storybook's own theme, not by the console's CSS, so they get
// the console's page colors here. The values mirror the tokens in src/index.css:
// Storybook's theme lightens and darkens colors, which a var() cannot take.
const base = {
  fontBase: "'IBM Plex Sans', system-ui, sans-serif",
  fontCode: "'IBM Plex Mono', ui-monospace, monospace",
}

const LIGHT = create({
  ...base,
  base: 'light',
  appContentBg: '#f4f7f9',
  appBg: '#ffffff',
  appBorderColor: '#dbe2e8',
  textColor: '#16202a',
  textMutedColor: '#56636f',
  colorSecondary: '#0076a4',
})

const DARK = create({
  ...base,
  base: 'dark',
  appContentBg: '#0e1418',
  appBg: '#1b252d',
  appBorderColor: '#2b3842',
  textColor: '#e4ecf1',
  textMutedColor: '#93a3b0',
  colorSecondary: '#4cbbe6',
})

/** Follows the `.dark` class that the theme toolbar sets on <html>. */
function subscribe(onChange: () => void) {
  const observer = new MutationObserver(onChange)
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] })
  return () => observer.disconnect()
}

const isDark = () => document.documentElement.classList.contains('dark')

/** The docs page in the theme picked in the toolbar; side by side keeps it light. */
export function ThemedDocsContainer(props: PropsWithChildren<DocsContainerProps>) {
  const dark = useSyncExternalStore(subscribe, isDark)
  return <DocsContainer {...props} theme={dark ? DARK : LIGHT} />
}
