import { useState, type ReactNode } from 'react'
import { send, useApi, useSaved, type Alerts as Data, type Fallen, type Wash } from './api.ts'
import { day, price, usd } from './format.ts'
import { Chevron, Notice, Screen } from './shared.tsx'
import { alertsTips } from './tips.ts'

const LIMITS = [20, 30, 50]
const FIRST = 10
const VERDICT = { 'possible buy': 'Possible buy', wait: 'Wait', avoid: 'Avoid' }

export function Alerts() {
  const { data, error, reload } = useApi<Data>('/api/alerts')
  const [shut, setShut] = useSaved<{ hits?: boolean; washes?: boolean }>('alerts.shut', {})
  const [all, setAll] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  if (!data) return <Screen tips={{}}><div className="scroll settings"><h1 className="title">Alerts</h1><Notice error={error} />{!error && <p className="loading">Loading…</p>}</div></Screen>

  const pick = async (pct: number) => {
    try {
      await send('PUT', '/api/alerts/limit', { pct })
      setProblem(null)
    } catch (e) {
      setProblem((e as Error).message)
    }
    await reload()
  }
  const section = (key: 'hits' | 'washes', title: string, count: number, about: string, body: ReactNode) => (
    <section className="alert-section">
      <h2><button type="button" data-tip={title} aria-expanded={!shut[key]} onClick={() => setShut((s) => ({ ...s, [key]: !s[key] }))}>
        <span className="grow">{title}<small>{about}</small></span><span className="count">{count}</span><Chevron open={!shut[key]} />
      </button></h2>
      {!shut[key] && body}
    </section>
  )
  const limits = LIMITS.includes(data.limit) ? LIMITS : [...LIMITS, data.limit].sort((a, b) => a - b)

  return (
    <Screen tips={alertsTips}>
      <div className="scroll settings alerts">
        <h1 className="title">Alerts</h1>
        <Notice status={data.status} error={error ?? problem} />
        {section('hits', 'Beaten down', data.hits.length, "Tickers you've traded that fell a lot", <>
          <div className="limit" data-tip="Drop limit"><span className="quiet">Alert me at a drop of</span>
            <div className="ranges">{limits.map((n) => <button key={n} type="button" aria-pressed={n === data.limit} onClick={() => void pick(n)}>{n}%</button>)}</div></div>
          {(all ? data.hits : data.hits.slice(0, FIRST)).map((h) => <Hit key={h.symbol} h={h} />)}
          {!data.hits.length && <div className="empty">Nothing you traded in the last 2 years is down that much.</div>}
          {data.hits.length > FIRST && !all && <button type="button" className="pill" onClick={() => setAll(true)}>Show all {data.hits.length}</button>}
          {!data.claude && data.hits.some((h) => !h.read) && <div className="note">Set CLAUDE_READS=yes in .env on your PC to get a short read on each one.</div>}
          {data.claude && !data.phone && <div className="note">Add an ntfy topic to .env on your PC to get these on your phone.</div>}
          {data.no_prices.length > 0 && <div className="note">No recent prices for {data.no_prices.join(', ')}.</div>}
        </>)}
        {section('washes', 'Possible wash sales', data.washes.length, `Losses since ${day(data.wash_since)}, bought again within 30 days`, <>
          {data.washes.map((w, i) => <WashCard key={i} w={w} />)}
          {!data.washes.length && <div className="empty">None found.</div>}
        </>)}
      </div>
    </Screen>
  )
}

const Hit = ({ h }: { h: Fallen }) => (
  <div className="card alert">
    <div className="alert-top" data-tip="Beaten down"><b className="grow">{h.symbol}</b><b className="loss">−{Math.round(h.drop)}%</b></div>
    <div className="quiet">{price(h.close)} now, from a high of {price(h.high)} on {day(h.high_day)}</div>
    {h.read && (
      <div className="read" data-tip="Claude's read">
        <div><b>Claude's read: {VERDICT[h.read.verdict]}</b> <span className="dim">{day(h.read.day)}</span></div>
        <p>{h.read.text}</p>
        <span className="small dim">A second opinion, not advice.</span>
      </div>
    )}
  </div>
)

const WashCard = ({ w }: { w: Wash }) => (
  <div className="card alert" data-tip="Possible wash sales">
    <div className="alert-top"><b className="grow">{w.symbol}</b><b className="loss">{usd(w.loss)}</b></div>
    <div className="quiet">Sold at {w.broker} on {day(w.day)}. Bought {w.buys.map((b, i) => (
      <span key={i}>{i > 0 && (i === w.buys.length - 1 ? ' and ' : ', ')}{b.ira && <b className="loss">in an IRA </b>}at {b.broker} on {day(b.day)}</span>
    ))}.</div>
  </div>
)
