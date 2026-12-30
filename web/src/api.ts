import { useCallback, useEffect, useRef, useState } from 'react'
import type { Snapshot } from './chart.ts'
import type { Range } from './format.ts'

export type Status = { as_of: string | null; warning: string | null }
/** null when live prices are not set up. */
export type Prices = { as_of: string | null; open: boolean; waiting: number; error: string | null } | null
export type Account = { id: string; name: string; broker: string; value: number; on: boolean }
export type BrokerRow = {
  name: string; realized: number; short: number; long: number; no_cost_sales: number; unrealized: number
  income: number; income_rows: { label: string; value: number }[]; cash: number | null
}
export type MarginResults = { own_cash: number; gain: number; average: number; most: number; days: number; no_price: string[] }
export type Overview = {
  range: Range; status: Status; prices: Prices; accounts: Account[]; history: Snapshot[]; brokers: BrokerRow[]; skipped_no_price: string[]
  margin: { interest: number; gold: number; rate_tiers: Tier[]
    borrowed_now: number | null; buying_power: number | null; results: MarginResults | null }
}
export type Sale = { broker: string; day: string; units: number; price: number; change_pct: number | null; change: number | null }
export type SoldRow = { symbol: string; sales: number; profit: number | null; price_now: number | null; last: Sale; first: Sale }
export type Sold = { range: Range; status: Status; prices: Prices; total: number; left_out: number; rows: SoldRow[]; splits_unchecked: string[] }
export type History = {
  symbol: string; earlier: number; more: boolean; sales: number; profit: number | null
  events: { broker: string; day: string; side: 'B' | 'S'; units: number; price: number; profit: number | null; net: number }[]
}
export type Holdings = {
  status: Status; prices: Prices; yellow: number; red: number; skipped_no_price: string[]
  rows: { symbol: string; term: string; value: number; gain: number; weight: number | null }[]
}
export type Tier = { up_to: number; rate: number }
export type AppSettings = {
  drop_limit_pct: number; weight_yellow_pct: number; weight_red_pct: number; rate_tiers: Tier[]
  accounts: (Omit<Account, 'broker'> & { can_import: boolean })[]; status: Status; syncing: boolean; password: boolean
}

export type Fallen = {
  symbol: string; drop: number; close: number; day: string; high: number; high_day: string
  read: { text: string; verdict: 'possible buy' | 'wait' | 'avoid'; day: string } | null
}
export type Wash = { symbol: string; broker: string; day: string; loss: number; buys: { broker: string; day: string; ira: boolean }[] }
export type Alerts = {
  status: Status; limit: number; hits: Fallen[]; no_prices: string[]; wash_since: string; washes: Wash[]; claude: boolean; phone: boolean
}
type Count = { what: string; count: number }
export type ImportPreview = {
  new: number; on_file: number; covered: number; first: string | null; last: string | null
  groups: { account: string; type: string; count: number }[]; unknown: Count[]; no_account: Count[]
}

/** Tells the app to show the sign-in page. */
export const lock = () => { dispatchEvent(new Event('locked')) }

export async function call(url: string, init?: RequestInit) {
  const r = await fetch(url, init)
  if (r.status === 401) lock()
  return r
}

export const send = (method: 'PUT' | 'POST', url: string, body?: unknown) =>
  write(method, url, 'application/json', body === undefined ? undefined : JSON.stringify(body))

export const upload = <T,>(url: string, file: File) => write('POST', url, 'text/csv', file) as Promise<T>

async function write(method: string, url: string, type: string, body?: BodyInit) {
  const r = await call(url, { method, headers: { 'Content-Type': type, 'X-Portfolio': '1' }, body })
  const data = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'That could not be saved. Check the values and try again.')
  return data
}

/** Loads a screen's data, keeps showing the old data while new data arrives, and refreshes when the app is reopened. */
export function useApi<T>(url: string) {
  const [state, set] = useState<{ data: T | null; url: string; error: string | null }>({ data: null, url, error: null })
  const latest = useRef(url)
  latest.current = url
  const reload = useCallback(async () => {
    try {
      const r = await call(url)
      if (r.status === 401) return
      if (!r.ok) throw new Error()
      const data = (await r.json()) as T
      if (latest.current === url) set({ data, url, error: null })
    } catch {
      if (latest.current === url) set((s) => ({ ...s, error: "Can't reach the app on your PC. Check that it is on and awake." }))
    }
  }, [url])
  useEffect(() => {
    void reload()
    const again = () => document.visibilityState === 'visible' && void reload()
    document.addEventListener('visibilitychange', again)
    return () => document.removeEventListener('visibilitychange', again)
  }, [reload])
  // Every few seconds while the market is open or prices are still arriving, otherwise once a minute.
  const prices = (state.data as { prices?: Prices } | null)?.prices
  const every = !prices ? 0 : prices.open || prices.waiting ? 5000 : 60000
  useEffect(() => {
    if (!every) return
    const t = setInterval(() => document.visibilityState === 'visible' && void reload(), every)
    return () => clearInterval(t)
  }, [every, reload])
  return { data: state.data, error: state.error, reload }
}

/** Like useState, but remembered between visits. */
export function useSaved<T>(key: string, first: T) {
  const [value, set] = useState<T>(() => {
    try {
      const old = localStorage.getItem(key)
      return old === null ? first : (JSON.parse(old) as T)
    } catch {
      return first
    }
  })
  const save = useCallback((next: T | ((old: T) => T)) => set((old) => {
    const v = typeof next === 'function' ? (next as (old: T) => T)(old) : next
    try { localStorage.setItem(key, JSON.stringify(v)) } catch { /* private mode: just don't remember */ }
    return v
  }), [key])
  return [value, save] as const
}
