import '@fontsource/ibm-plex-sans/latin-400.css'
import '@fontsource/ibm-plex-sans/latin-500.css'
import '@fontsource/ibm-plex-sans/latin-600.css'
import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Alerts } from './Alerts.tsx'
import { Holdings } from './Holdings.tsx'
import { Overview } from './Overview.tsx'
import { Settings } from './Settings.tsx'
import { ViewButton } from './shared.tsx'
import { SignIn } from './SignIn.tsx'
import { Sold } from './Sold.tsx'
import './styles.css'

const TABS = [
  ['Overview', '#/', 'M3 17l5-6 4 3 7-9'],
  ['Sold', '#/sold', 'M6 16L16 6M8 6h8v8'],
  ['Holdings', '#/holdings', 'M4 6h14M4 11h14M4 16h9'],
  ['Alerts', '#/alerts', 'M5 15h12l-1.5-2.5V9a4.5 4.5 0 0 0-9 0v3.500zM9.500 18h3'],
] as const

function App() {
  const [hash, setHash] = useState(location.hash)
  useEffect(() => {
    const go = () => setHash(location.hash)
    addEventListener('hashchange', go)
    return () => removeEventListener('hashchange', go)
  }, [])
  const [page = '', detail] = hash.replace(/^#\//, '').split('/')
  const symbol = detail ? decodeURIComponent(detail) : null
  const tab = page === 'sold' ? 'Sold' : page === 'holdings' ? 'Holdings' : page === 'alerts' ? 'Alerts' : 'Overview'
  return (
    <div className="app">
      {page === 'sold' ? <Sold symbol={symbol} /> : page === 'holdings' ? <Holdings /> : page === 'settings' ? <Settings />
        : page === 'alerts' ? <Alerts /> : <Overview />}
      <nav>
        {TABS.map(([name, href, path]) => (
          <a key={name} href={href} aria-current={tab === name ? 'page' : undefined}>
            <svg width="22" height="22" viewBox="0 0 22 22" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={path} /></svg>{name}
          </a>
        ))}
      </nav>
      <ViewButton />
    </div>
  )
}

const IDLE = 15 * 60 * 1000

/** Shows the sign-in page when the server asks for it, or right away when the app was left alone too long. */
function Gate() {
  const [locked, setLocked] = useState(false)
  useEffect(() => {
    let left = 0
    const onLock = () => setLocked(true)
    const onSwitch = () => {
      if (document.visibilityState === 'hidden') left = Date.now()
      else if (left && Date.now() - left > IDLE && location.hostname !== '127.0.0.1' && location.hostname !== 'localhost') setLocked(true)
    }
    addEventListener('locked', onLock)
    document.addEventListener('visibilitychange', onSwitch)
    return () => { removeEventListener('locked', onLock); document.removeEventListener('visibilitychange', onSwitch) }
  }, [])
  return locked ? <SignIn done={() => setLocked(false)} /> : <App />
}

createRoot(document.getElementById('root')!).render(<StrictMode><Gate /></StrictMode>)
