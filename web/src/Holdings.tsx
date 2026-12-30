import { useState } from 'react'
import { useApi, useSaved, type Holdings as Data } from './api.ts'
import { signed, tone, usd } from './format.ts'
import { BrokerButtons, Notice, PriceTime, Screen, SortHead, type Broker } from './shared.tsx'
import { nextSort, sortRows, type Sort } from './sort.ts'
import { holdingsTips } from './tips.ts'

type Key = 'symbol' | 'value' | 'gain' | 'weight'

export function Holdings() {
  const [broker, setBroker] = useSaved<Broker>('holdings.broker', 'All')
  const [sort, setSort] = useState<Sort<Key>>({ by: null, dir: 1 })
  const { data, error } = useApi<Data>(`/api/holdings?broker=${encodeURIComponent(broker)}`)
  const yellow = data?.yellow ?? 5, red = data?.red ?? 10
  const rows = data ? sortRows(data.rows, sort, (r, k) => r[k]) : []
  const tap = (k: Key, start: 1 | -1) => () => setSort(nextSort(sort, k, start))
  const level = (w: number | null) => (w === null ? '' : w > red ? 'red' : w > yellow ? 'yellow' : '')
  return (
    <Screen tips={holdingsTips(yellow, red)}>
      <div className="fixed holdings-top">
        <Notice status={data?.status} prices={data?.prices} error={error} />
        <div><h1 className="title">Holdings</h1><div className="quiet">Days shown are until a holding turns long-term</div></div>
        <BrokerButtons value={broker} pick={setBroker} />
        <div className="heads">
          <SortHead k="symbol" className="grow" label="Ticker" tip="Ticker" sort={sort} tap={tap('symbol', 1)} />
          <SortHead k="value" className="w78" label="Value" tip="Value" sort={sort} tap={tap('value', -1)} />
          <SortHead k="gain" className="w74" label="Gain" tip="Gain" sort={sort} tap={tap('gain', -1)} />
          <SortHead k="weight" className="w78" label="Of total" tip="Of total" sort={sort} tap={tap('weight', -1)} />
        </div>
      </div>
      <div className="scroll list">
        {rows.map((r) => (
          <div key={r.symbol} className="holding">
            <div className="grow" data-tip="Ticker"><b className="sym">{r.symbol}</b><small>{r.term}</small></div>
            <span className="w78" data-tip="Value">{usd(r.value)}</span>
            <span className={`w74 ${tone(r.gain)}`} data-tip="Gain">{signed(r.gain)}</span>
            <span className="w78" data-tip="Of total"><span className={`weight ${level(r.weight)}`}>{r.weight === null ? '–' : r.weight.toFixed(1) + '%'}</span></span>
          </div>
        ))}
        {data && rows.length === 0 && <div className="empty">Nothing held here.</div>}
        {!data && !error && <p className="loading">Loading…</p>}
        <div className="legend small dim">
          <span><i style={{ background: '#F2C94C' }} />Over {yellow}%</span><span><i style={{ background: '#D93A3A' }} />Over {red}%</span><a href="#/settings">You set the limits</a>
        </div>
        {data && <div className="note"><PriceTime prices={data.prices} status={data.status} /> Funds and coins keep the price from the last sync. Cash, the 401(k) and the ESPP are not listed, but they count in the total.
          {data.skipped_no_price.length > 0 && ` ${data.skipped_no_price.join(', ')} is left out because it has no price.`}</div>}
      </div>
    </Screen>
  )
}
