import { useEffect, useState } from 'react'
import { call, lock, send, useApi, type AppSettings, type Status } from './api.ts'
import { DataFiles } from './DataFiles.tsx'
import { usd } from './format.ts'
import { AsOf, Notice, Screen } from './shared.tsx'

type Form = { drop: string; yellow: string; red: string; tiers: { up_to: string; rate: string }[] }
const toForm = (s: AppSettings): Form => ({
  drop: String(s.drop_limit_pct), yellow: String(s.weight_yellow_pct), red: String(s.weight_red_pct),
  tiers: s.rate_tiers.map((t) => ({ up_to: String(t.up_to), rate: t.rate.toFixed(2) })),
})

export function Settings() {
  const { data, error, reload } = useApi<AppSettings>('/api/settings')
  const [form, setForm] = useState<Form | null>(null)
  const [message, setMessage] = useState<{ text: string; bad?: boolean } | null>(null)
  const [saving, setSaving] = useState(false)
  const [sync, setSync] = useState<{ on: boolean; status?: Status; note?: string }>({ on: false })
  const syncing = sync.on || !!data?.syncing

  useEffect(() => { if (data) setForm((f) => f ?? toForm(data)) }, [data])
  useEffect(() => {
    if (!syncing) return
    const t = setInterval(async () => {
      try {
        const s = (await (await call('/api/sync')).json()) as { syncing: boolean; status: Status }
        if (!s.syncing) { await reload(); setSync({ on: false, status: s.status, note: s.status.warning ? undefined : 'Up to date.' }) }
      } catch { /* the PC may be busy; try again on the next tick */ }
    }, 2000)
    return () => clearInterval(t)
  }, [syncing, reload])

  const back = <a className="back" href="#/">‹ Overview</a>
  if (!data || !form) return <Screen tips={{}}><div className="scroll settings">{back}<Notice error={error} />{!error && <p className="loading">Loading…</p>}</div></Screen>

  const save = async () => {
    setSaving(true)
    try {
      await send('PUT', '/api/settings', {
        drop_limit_pct: form.drop, weight_yellow_pct: form.yellow, weight_red_pct: form.red, rate_tiers: form.tiers,
      })
      setMessage({ text: 'Saved.' })
      await reload()
    } catch (e) {
      setMessage({ text: (e as Error).message, bad: true })
    }
    setSaving(false)
  }
  const include = async (id: string, on: boolean) => {
    try {
      await send('PUT', `/api/accounts/${encodeURIComponent(id)}`, { on })
      setMessage(null)
    } catch (e) {
      setMessage({ text: (e as Error).message, bad: true })
    }
    await reload()
  }
  const start = async () => {
    setSync({ on: true })
    try { await send('POST', '/api/sync') } catch (e) { setSync({ on: false, note: (e as Error).message }) }
  }
  const edit = (patch: Partial<Form>) => { setForm({ ...form, ...patch }); setMessage(null) }
  const tier = (i: number, patch: Partial<Form['tiers'][number]>) => edit({ tiers: form.tiers.map((t, j) => (j === i ? { ...t, ...patch } : t)) })
  const changed = JSON.stringify(form) !== JSON.stringify(toForm(data))

  return (
    <Screen tips={{}}>
      <div className="scroll settings">
        {back}
        <h1 className="title">Settings</h1>
        <Notice status={data.status} error={error} />

        <h2>Accounts in your total</h2>
        <div className="card picker">
          {data.accounts.map((a) => (
            <label key={a.id} data-on={a.on}><input type="checkbox" checked={a.on} onChange={(e) => void include(a.id, e.target.checked)} /><span className="grow">{a.name}</span><span>{usd(a.value)}</span></label>
          ))}
        </div>

        <h2>Data</h2>
        <div className="card">
          <div className="setting"><span className="grow"><AsOf status={data.status} /><small>Syncs by itself every day at 6:30 PM.</small></span>
            <button type="button" className="pill" disabled={syncing} onClick={() => void start()}>{syncing ? 'Syncing…' : 'Sync now'}</button></div>
          {(syncing || sync.note) && <div className="small dim" role="status">{syncing ? 'This takes about half a minute.' : sync.note}</div>}
        </div>

        <DataFiles accounts={data.accounts} saved={reload} />

        <h2>Limits</h2>
        <div className="card">
          <Field label="Alert when a stock falls" value={form.drop} set={(drop) => edit({ drop })} after="%" />
          <Field label="Yellow when a holding is over" value={form.yellow} set={(yellow) => edit({ yellow })} after="%" />
          <Field label="Red when a holding is over" value={form.red} set={(red) => edit({ red })} after="%" />
        </div>

        <h2>Robinhood margin rates</h2>
        <div className="card">
          {form.tiers.map((t, i) => (
            <div key={i} className="setting">
              <label className="grow inline">Up to $<input inputMode="decimal" aria-label={`Loan size ${i + 1}`} className="wide" value={t.up_to} onChange={(e) => tier(i, { up_to: e.target.value })} /></label>
              <label className="inline"><input inputMode="decimal" aria-label={`Yearly rate ${i + 1}`} value={t.rate} onChange={(e) => tier(i, { rate: e.target.value })} />%</label>
            </div>
          ))}
        </div>
        {message && <div className={message.bad ? 'loss' : 'gain'} role="status">{message.text}</div>}
        <button type="button" className="got-it" disabled={!changed || saving} onClick={() => void save()}>{saving ? 'Saving…' : 'Save limits and rates'}</button>

        {data.password && <button type="button" className="pill lock-now" onClick={() => void send('POST', '/api/logout').then(lock, (e: Error) => setMessage({ text: e.message, bad: true }))}>Lock now</button>}
      </div>
    </Screen>
  )
}

const Field = ({ label, value, set, after }: { label: string; value: string; set: (v: string) => void; after: string }) => (
  <label className="setting"><span className="grow">{label}</span><span className="inline"><input inputMode="decimal" value={value} onChange={(e) => set(e.target.value)} />{after}</span></label>
)
