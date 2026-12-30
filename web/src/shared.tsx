import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from 'react'
import type { Prices, Status } from './api.ts'
import { RANGES, when, type Range } from './format.ts'
import type { Sort } from './sort.ts'

export const BROKERS = ['All', 'Robinhood', 'Fidelity', 'E*Trade'] as const
export type Broker = (typeof BROKERS)[number]

/** The PC view needs a PC-sized window, where you can also choose the phone view. Phones are never this wide. */
const pcWindow = matchMedia('(min-width: 960px)')
let phoneChosen = false
try { phoneChosen = localStorage.getItem('view') === 'phone' } catch { /* private mode: just don't remember */ }
const isWide = () => pcWindow.matches && !phoneChosen
const listeners = new Set<() => void>()
const viewChanged = () => { document.documentElement.toggleAttribute('data-wide', isWide()); listeners.forEach((f) => f()) }
pcWindow.addEventListener('change', viewChanged)
viewChanged()
const listen = (f: () => void) => { listeners.add(f); return () => { listeners.delete(f) } }

export const useWide = () => useSyncExternalStore(listen, isWide)

export function ViewButton() {
  const wide = useWide(), pc = useSyncExternalStore(listen, () => pcWindow.matches)
  return pc && (
    <button type="button" className="pill view-button" onClick={() => {
      phoneChosen = wide
      try { localStorage.setItem('view', wide ? 'phone' : 'pc') } catch { /* not remembered */ }
      viewChanged()
    }}>{wide ? 'Phone view' : 'PC view'}</button>
  )
}

/** Hold anything marked data-tip for half a second to read what it means. A right-click does the same. */
export function Screen({ tips, children }: { tips: Record<string, string>; children: ReactNode }) {
  const [tip, setTip] = useState<string | null>(null)
  const timer = useRef(0), held = useRef(false), at = useRef([0, 0]), ok = useRef<HTMLButtonElement>(null)
  const stop = () => clearTimeout(timer.current)
  const find = (e: { target: EventTarget }) => {
    const key = (e.target as Element).closest?.('[data-tip]')?.getAttribute('data-tip')
    return key && tips[key] ? key : null
  }
  useEffect(() => stop, [])
  useEffect(() => {
    if (!tip) return
    ok.current?.focus({ preventScroll: true })
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && setTip(null)
    addEventListener('keydown', esc)
    return () => removeEventListener('keydown', esc)
  }, [tip])
  return (
    <div className="screen"
      onPointerDown={(e) => {
        stop(); held.current = false; at.current = [e.clientX, e.clientY]
        const key = find(e)
        if (key && !tip) timer.current = window.setTimeout(() => { held.current = true; setTip(key) }, 500)
      }}
      onPointerMove={(e) => { if (Math.hypot(e.clientX - at.current[0], e.clientY - at.current[1]) > 10) stop() }}
      onPointerUp={stop} onPointerCancel={stop}
      onContextMenu={(e) => { const key = find(e); if (key) { e.preventDefault(); stop(); if (!tip) { held.current = e.button !== 2; setTip(key) } } }}
      onClickCapture={(e) => { if (held.current) { held.current = false; e.stopPropagation(); e.preventDefault() } }}>
      {children}
      {tip && (
        <div className="sheet">
          <button type="button" className="shade" aria-label="Close" onClick={() => setTip(null)} />
          <div role="dialog" aria-modal="true" aria-label={tip} className="panel">
            <div className="panel-title">{tip}</div>
            <div className="panel-text">{tips[tip]}</div>
            <button ref={ok} type="button" className="got-it" onClick={() => setTip(null)}>Got it</button>
          </div>
        </div>
      )}
    </div>
  )
}

export function Notice({ status, prices, error }: { status?: Status; prices?: Prices; error: string | null }) {
  const text = error ?? status?.warning ?? prices?.error
  return text ? <div className="notice" role="status">{text}</div> : null
}

export const PriceTime = ({ prices, status }: { prices: Prices; status: Status }) =>
  !prices?.as_of || prices.error ? <AsOf status={status} /> : prices.open ? <>Live prices.</> : <>Prices {when(prices.as_of)}.</>

export const AsOf = ({ status }: { status: Status }) => (status.as_of ? <>As of {when(status.as_of)}.</> : <>No data yet.</>)

export const RangeButtons = ({ value, pick }: { value: Range; pick: (r: Range) => void }) => (
  <div className="ranges">
    {RANGES.map((r) => <button key={r} type="button" data-tip="Time range" aria-pressed={r === value} onClick={() => pick(r)}>{r}</button>)}
  </div>
)

export const BrokerButtons = ({ value, pick }: { value: Broker; pick: (b: Broker) => void }) => (
  <div className="brokers">
    {BROKERS.map((b) => <button key={b} type="button" data-tip="Broker" aria-pressed={b === value} onClick={() => pick(b)}>{b}</button>)}
  </div>
)

export function SortHead<K extends string>({ k, label, tip, sort, tap, className }: {
  k: K; label: ReactNode; tip: string; sort: Sort<K>; tap: () => void; className: string
}) {
  const on = sort.by === k
  return (
    <button type="button" data-tip={tip} className={`head ${className}`} aria-pressed={on} onClick={tap}
      aria-label={`Sort by ${tip}${on ? (sort.dir > 0 ? ', lowest first' : ', highest first') : ''}`}>
      <span>{label}{on ? (sort.dir > 0 ? ' ↑' : ' ↓') : ''}</span>
    </button>
  )
}

export const Chevron = ({ open }: { open: boolean }) => (
  <svg className="chevron" data-open={open} width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="#A7B3BF" strokeWidth="2"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 6l5 5 5-5" /></svg>
)
