import { useRef, useState } from 'react'
import { upload, type AppSettings, type ImportPreview } from './api.ts'
import { day } from './format.ts'

/** Older history in, everything out. The preview always comes before saving. */
export function DataFiles({ accounts, saved }: { accounts: AppSettings['accounts']; saved: () => Promise<void> }) {
  const can = accounts.filter((a) => a.can_import)
  const input = useRef<HTMLInputElement>(null)
  const [account, setAccount] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [seen, setSeen] = useState<ImportPreview | null>(null)
  const [note, setNote] = useState<{ text: string; bad?: boolean } | null>(null)
  const [busy, setBusy] = useState(false)

  const run = async (f: File, to: string, save: boolean) => {
    setBusy(true); setNote(null)
    try {
      const r = await upload<ImportPreview>(`/api/import?account=${encodeURIComponent(to)}&save=${save}`, f)
      if (save) { setSeen(null); setFile(null); setNote({ text: `Added ${r.new.toLocaleString('en-US')} rows.` }); await saved() }
      else setSeen(r)
    } catch (e) {
      setSeen(null); setNote({ text: (e as Error).message, bad: true })
    }
    setBusy(false)
  }

  return <>
    <h2>Older history</h2>
    <div className="card files">
      <div className="small dim">Add a Fidelity or E*Trade history file (CSV). You see what's in it before anything is saved.</div>
      {can.length > 0 && <label className="setting"><span className="grow">Account</span>
        <select value={account} onChange={(e) => { setAccount(e.target.value); if (file) void run(file, e.target.value, false) }}>
          <option value="">Named in the file</option>
          {can.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select></label>}
      <input ref={input} type="file" accept=".csv,text/csv" hidden onChange={(e) => {
        const f = e.target.files?.[0]
        e.target.value = ''
        if (f) { setFile(f); void run(f, account, false) }
      }} />
      <div className="setting">
        <button type="button" className="pill" disabled={busy} onClick={() => input.current?.click()}>{busy ? 'Reading…' : 'Choose a file'}</button>
        <a className="pill export" href="/api/export" download>Download all trades</a>
      </div>
      {seen && file && <div className="found">
        <b>{seen.new.toLocaleString('en-US')} new rows{seen.first && seen.last && `, ${day(seen.first)} to ${day(seen.last)}`}</b>
        {seen.groups.map((g) => <div key={g.account + g.type} className="found-row"><span className="grow">{g.account}, {g.type.toLowerCase()}</span><span>{g.count}</span></div>)}
        {seen.on_file > 0 && <div className="small dim">{seen.on_file} are already saved.</div>}
        {seen.covered > 0 && <div className="small dim">{seen.covered} are left out, because the broker connection already covers those days.</div>}
        {seen.unknown.length > 0 && <div className="small dim">Not read: {seen.unknown.map((u) => `${u.what} (${u.count})`).join(', ')}.</div>}
        {seen.no_account.length > 0 && <div className="small loss">No matching account: {seen.no_account.map((u) => `${u.what} (${u.count})`).join(', ')}. Pick the account above.</div>}
        {seen.new > 0 && <button type="button" className="got-it" disabled={busy} onClick={() => void run(file, account, true)}>Add these rows</button>}
      </div>}
      {note && <div className={`small ${note.bad ? 'loss' : 'gain'}`} role="status">{note.text}</div>}
    </div>
  </>
}
