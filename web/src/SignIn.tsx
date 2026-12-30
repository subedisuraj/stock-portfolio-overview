import { useState, type FormEvent } from 'react'
import { send } from './api.ts'

export function SignIn({ done }: { done: () => void }) {
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      await send('POST', '/api/login', { password })
      done()
    } catch (x) {
      // A failed connection has the browser's own wording, which says nothing useful.
      setError(x instanceof TypeError ? "Can't reach the app on your PC. Check that it is on and awake." : (x as Error).message)
      setPassword('')
      setBusy(false)
    }
  }
  return (
    <div className="app">
      <form className="sign-in" onSubmit={(e) => void submit(e)}>
        <img src="/icon-192.png" alt="" width="72" height="72" />
        <h1 className="title">Portfolio</h1>
        {/* Lets the phone's password manager save and fill this. */}
        <input className="for-manager" type="text" name="username" autoComplete="username" value="portfolio" readOnly tabIndex={-1} aria-hidden="true" />
        <input type="password" name="password" autoComplete="current-password" aria-label="Password" placeholder="Password" required
          value={password} onChange={(e) => { setPassword(e.target.value); setError(null) }} />
        <button type="submit" className="got-it" disabled={busy || !password}>{busy ? 'Signing in…' : 'Sign in'}</button>
        <div className="loss" role="alert">{error}</div>
      </form>
    </div>
  )
}
