import { Tabs as BaseTabs } from '@base-ui/react/tabs'
import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react'
import { Icon } from '@/components/Icon'
import { Button } from '@/components/ui/Button'
import { Tooltip, TooltipProvider } from '@/components/ui/Tooltip'
import { cn } from '@/lib/cn'

const MIN_WIDTH = 200
const MAX_WIDTH = 480
const DEFAULT_WIDTH = 280
const STEP = 16

interface PanelState {
  width: number
  collapsed: boolean
}

function storageKey(name: string) {
  return `ternakdata:explorer:${name}`
}

function loadPanel(name: string): PanelState {
  try {
    const saved = JSON.parse(window.localStorage.getItem(storageKey(name)) ?? 'null') as Partial<
      PanelState
    > | null
    return {
      width: clamp(saved?.width ?? DEFAULT_WIDTH),
      collapsed: saved?.collapsed === true,
    }
  } catch {
    return { width: DEFAULT_WIDTH, collapsed: false }
  }
}

function savePanel(name: string, state: PanelState) {
  try {
    window.localStorage.setItem(storageKey(name), JSON.stringify(state))
  } catch {
    // Ignore storage failures (for example, restricted browsing modes).
  }
}

function clamp(width: number) {
  return Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, Math.round(width)))
}

/** One of the things an explorer's panel shows, such as files or the catalog. */
export interface ExplorerView {
  /** Names it in `view`, and on the switch when there are several: "Files". */
  label: string
  /** Buttons beside the heading, such as a + menu. */
  actions?: ReactNode
  /** A filter and a tree. It scrolls, and is kept while another view or none shows. */
  panel: ReactNode
  /** A line below the panel that does not scroll. */
  footer?: ReactNode
}

/** Set on the panel, for an editor to know that the focus only went there. */
export const EXPLORER_PANEL = 'data-explorer-panel'

/**
 * The Explorer template: a panel on the left (a tree, its filter and its + menu) and the
 * selected object on the right, both full height. The panel collapses to a thin rail and
 * resizes by its edge, with the pointer or with the arrow keys; both are kept per explorer in
 * this browser. With several `views`, a switch takes the place of the heading.
 */
export function Explorer({
  name,
  label,
  title,
  views,
  view = views[0].label,
  onViewChange,
  onPanelFocusChange,
  openSignal = 0,
  children,
}: {
  /** Which explorer, for the saved width: "catalog". */
  name: string
  /** The panel's accessible name: "Catalog tree". */
  label: string
  /** The panel's heading: "Catalog". */
  title: string
  /** The panel's content. */
  views: [ExplorerView, ...ExplorerView[]]
  /** The label of the view that shows. */
  view?: string
  onViewChange?: (view: string) => void
  /** Whether the focus is in the panel, or in a menu opened from it. */
  onPanelFocusChange?: (focused: boolean) => void
  /** Increment to expand the panel without moving focus to the hide button. */
  openSignal?: number
  /** The selected object's view: a detail layout or an `EditorPage`. */
  children: ReactNode
}) {
  const [state, setState] = useState(() => loadPanel(name))
  // The views shown so far: one is made when it first shows, and kept from then on.
  const [made, setMade] = useState<readonly string[]>([])
  if (!state.collapsed && !made.includes(view)) {
    setMade([...made, view])
  }
  const drag = useRef<{ startX: number; startWidth: number } | null>(null)
  const showButton = useRef<HTMLButtonElement>(null)
  const hideButton = useRef<HTMLButtonElement>(null)
  const lastOpenSignal = useRef(openSignal)
  // Hiding or showing the panel removes the focused control, so focus moves to the one
  // that undoes it.
  const moveFocus = useRef(false)

  useEffect(() => {
    if (openSignal === lastOpenSignal.current) {
      return
    }
    lastOpenSignal.current = openSignal
    setState((prev) => {
      if (!prev.collapsed) {
        return prev
      }
      const next = { ...prev, collapsed: false }
      savePanel(name, next)
      return next
    })
  }, [name, openSignal])

  useEffect(() => {
    if (moveFocus.current) {
      moveFocus.current = false
      ;(state.collapsed ? showButton : hideButton).current?.focus()
    }
  }, [state.collapsed])

  function setCollapsed(collapsed: boolean) {
    moveFocus.current = true
    update({ ...state, collapsed })
  }

  function update(next: PanelState) {
    setState(next)
    savePanel(name, next)
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const widths: Record<string, number> = {
      ArrowLeft: state.width - STEP,
      ArrowRight: state.width + STEP,
      Home: MIN_WIDTH,
      End: MAX_WIDTH,
    }
    if (event.key in widths) {
      event.preventDefault()
      update({ ...state, width: clamp(widths[event.key]) })
    } else if (event.key === 'Enter') {
      event.preventDefault()
      setCollapsed(true)
    }
  }

  function onPointerDown(event: PointerEvent<HTMLDivElement>) {
    event.currentTarget.setPointerCapture(event.pointerId)
    drag.current = { startX: event.clientX, startWidth: state.width }
  }

  function onPointerMove(event: PointerEvent<HTMLDivElement>) {
    if (drag.current) {
      setState({
        ...state,
        width: clamp(drag.current.startWidth + event.clientX - drag.current.startX),
      })
    }
  }

  function onPointerUp() {
    if (drag.current) {
      drag.current = null
      savePanel(name, state)
    }
  }

  const several = views.length > 1
  const heading = several ? (
    <BaseTabs.List
      aria-label={label}
      activateOnFocus
      className="flex w-fit rounded-full bg-hover p-0.5"
    >
      {views.map((each) => (
        <BaseTabs.Tab
          key={each.label}
          value={each.label}
          className={cn(
            'h-6.5 cursor-pointer rounded-full px-3 text-sm font-medium text-muted hover:text-text pointer-coarse:h-9',
            'focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent',
            'data-[active]:bg-surface data-[active]:text-text data-[active]:shadow-sm dark:data-[active]:bg-border',
          )}
        >
          {each.label}
        </BaseTabs.Tab>
      ))}
    </BaseTabs.List>
  ) : (
    <h2 className="m-0 truncate">{title}</h2>
  )

  const content = (
    <>
      <div className="flex items-center justify-between gap-2 pt-4 pr-3 pb-2 pl-4">
        {heading}
        <div className="flex items-center gap-0.5">
          {views.find((each) => each.label === view)?.actions}
          <Tooltip label={`Hide ${title.toLowerCase()} panel`}>
            <Button
              type="button"
              variant="quiet"
              size="sm"
              iconOnly
              aria-label={`Hide ${title.toLowerCase()} panel`}
              className="size-7 border-transparent text-muted hover:text-text"
              ref={hideButton}
              onClick={() => setCollapsed(true)}
            >
              <Icon name="panel-close" strokeWidth={2} />
            </Button>
          </Tooltip>
        </div>
      </div>
      {views.map((each) => {
        const body = made.includes(each.label) && (
          <>
            <PanelScroll shown={!state.collapsed && each.label === view}>{each.panel}</PanelScroll>
            {each.footer}
          </>
        )
        return several ? (
          <BaseTabs.Panel
            key={each.label}
            value={each.label}
            keepMounted
            // What is in it takes the focus.
            tabIndex={-1}
            className="flex min-h-0 flex-1 flex-col outline-none"
          >
            {body}
          </BaseTabs.Panel>
        ) : (
          <div key={each.label} className="flex min-h-0 flex-1 flex-col">
            {body}
          </div>
        )
      })}
    </>
  )

  return (
    <TooltipProvider>
      <div className="flex h-[calc(100dvh-var(--mobile-bar))] min-h-0 md:h-dvh">
        {state.collapsed && (
          <div className="flex shrink-0 flex-col items-center border-r border-border bg-bg px-1.5 pt-4">
            <Tooltip label={`Show ${title.toLowerCase()} panel`} side="right">
              <Button
                type="button"
                variant="quiet"
                iconOnly
                aria-label={`Show ${title.toLowerCase()} panel`}
                ref={showButton}
                className="border-transparent text-muted hover:text-text"
                onClick={() => setCollapsed(false)}
              >
                <Icon name="panel-open" strokeWidth={2} />
              </Button>
            </Tooltip>
          </div>
        )}
        {/* Hidden rather than gone while collapsed: it comes back as it was. */}
        <aside
          {...{ [EXPLORER_PANEL]: '' }}
          aria-label={label}
          hidden={state.collapsed}
          style={{ width: state.width }}
          onFocus={() => onPanelFocusChange?.(true)}
          onBlur={() => onPanelFocusChange?.(false)}
          className="flex shrink-0 flex-col bg-bg max-md:max-w-[70vw]"
        >
          {several ? (
            <BaseTabs.Root
              value={view}
              onValueChange={(next: string) => onViewChange?.(next)}
              className="flex min-h-0 flex-1 flex-col"
            >
              {content}
            </BaseTabs.Root>
          ) : (
            content
          )}
        </aside>
        {/* The ARIA window splitter: a focusable separator whose value is the panel's width. */}
        {!state.collapsed && (
          <div
            role="separator"
            aria-orientation="vertical"
            aria-label={`Resize ${title.toLowerCase()} panel`}
            aria-valuenow={state.width}
            aria-valuemin={MIN_WIDTH}
            aria-valuemax={MAX_WIDTH}
            tabIndex={0}
            onKeyDown={onKeyDown}
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={onPointerUp}
            onPointerCancel={onPointerUp}
            className={cn(
              'relative w-px shrink-0 cursor-col-resize touch-none bg-border outline-none',
              // A wider hit area than the 1px line, and the accent line while in use.
              'before:absolute before:inset-y-0 before:-left-1 before:w-[9px] before:content-[""]',
              'hover:bg-accent focus-visible:w-[3px] focus-visible:bg-accent active:bg-accent',
            )}
          />
        )}
        <div className="flex min-w-0 flex-1 flex-col overflow-auto">{children}</div>
      </div>
    </TooltipProvider>
  )
}

/** A view's scrolling part. A browser may forget the scroll position of what it does not show. */
function PanelScroll({ shown, children }: { shown: boolean; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null)
  const top = useRef(0)
  useLayoutEffect(() => {
    if (shown && box.current) {
      box.current.scrollTop = top.current
    }
  }, [shown])
  return (
    <div
      ref={box}
      onScroll={(event) => {
        if (shown) {
          top.current = event.currentTarget.scrollTop
        }
      }}
      className="min-h-0 flex-1 overflow-y-auto px-2 pb-4"
    >
      {children}
    </div>
  )
}
