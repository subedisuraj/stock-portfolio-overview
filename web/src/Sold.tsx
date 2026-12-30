import { useState } from 'react'
import { useApi, useSaved, type History, type Sold as Data } from './api.ts'
import { day, percent, price, shareCount, shares, signed, span, tone, type Range } from './format.ts'
import { BrokerButtons, Notice, PriceTime, RangeButtons, Screen, SortHead, useWide, type Broker } from './shared.tsx'
import { nextSort, sortRows, type Sort } from './sort.ts'
import { soldTips } from './tips.ts'

type Key = 'symbol' | 'change' | 'profit'
const profitText = (n: number | null) => (n === null ? 'No cost' : signed(n))

export function Sold({ symbol }: { symbol: string | null }) {
  const [range, setRange] = useSaved<Range>('sold.range', 'YTD')
  const [broker, setBroker] = useSaved<Broker>('sold.broker', 'All')
  const [first, setFirst] = useSaved('sold.first', false)
  const [sort, setSort] = useState<Sort<Key>>({ by: null, dir: 1 })
  const query = `range=${range}&broker=${encodeURIComponent(broker)}`
  const { data, error } = useApi<Data>(`/api/sold?${query}`)
  const wide = useWide()
  if (symbol && !wide) return <Ticker symbol={symbol} range={range} broker={broker} query={query} />

  const which = first ? 'first' : 'last'
  const rows = data ? sortRows(data.rows, sort, (r, k) => (k === 'symbol' ? r.symbol : k === 'profit' ? r.profit : r[which].change)) : []
  const tap = (k: Key, start: 1 | -1) => () => setSort(nextSort(sort, k, start))
  const shown = wide ? symbol ?? rows[0]?.symbol : null
  const list = (
    <Screen tips={soldTips}>
      <div className="fixed sold-top">
        <Notice status={data?.status} prices={data?.prices} error={error} />
        <div className="title-row">
          <div className="grow"><h1 className="title">Sold</h1><div className="quiet">{wide ? 'Pick a ticker to see its history' : 'Tap a ticker for its history'}</div></div>
          <div data-tip="Total profit" className="right"><div className={`sold-total ${tone(data?.total ?? null)}`}>{signed(data?.total ?? null)}</div><div className="quiet">{span(range)}</div></div>
        </div>
        <BrokerButtons value={broker} pick={setBroker} />
        <RangeButtons value={range} pick={setRange} />
        <div className="heads">
          <SortHead k="symbol" className="grow" label="Ticker" tip="Ticker" sort={sort} tap={tap('symbol', 1)} />
          <button type="button" data-tip="Last sold at" className="head w96 flip" onClick={() => setFirst(!first)}>
            <span><span className="flip-label">{first ? 'First sold at' : 'Last sold at'}</span><br />price now</span>
          </button>
          <SortHead k="change" className="w62" label={<>Change<br />since</>} tip="Change since" sort={sort} tap={tap('change', -1)} />
          <SortHead k="profit" className="w84" label={<>Your profit<br />or loss</>} tip="Your profit or loss" sort={sort} tap={tap('profit', -1)} />
        </div>
      </div>
      <div className="scroll list">
        {rows.map((r) => {
          const s = r[which]
          return (
            <a key={r.symbol} className="sold-row" aria-current={r.symbol === shown || undefined} href={`#/sold/${encodeURIComponent(r.symbol)}`}>
              <span className="grow" data-tip="Ticker"><b className="sym">{r.symbol}</b><small>{s.broker}, {day(s.day)}</small><small>{shareCount(s.units)}</small></span>
              <span className="w88" data-tip="Last sold at">{price(s.price)}<small>{price(r.price_now)}</small></span>
              <span className="w62 soft" data-tip="Change since">{percent(s.change_pct)}{s.change !== null && <small className={`strong ${Math.round(s.change) === 0 ? 'dim' : s.change < 0 ? 'loss' : 'good'}`}>{signed(s.change)}</small>}</span>
              <span className={`w84 strong ${tone(r.profit)}`} data-tip="Your profit or loss">{profitText(r.profit)}</span>
            </a>
          )
        })}
        {data && rows.length === 0 && <div className="empty">Nothing bought and then sold here in this period.</div>}
        {!data && !error && <p className="loading">Loading…</p>}
        <div className="note">
          Each ticker starts at its first buy in this period. Sales before that are left out here{data && Math.round(data.left_out) !== 0 && <> ({signed(data.left_out)})</>}, but still count on the Overview.{' '}
          Change since: the percentage is the price move. The dollars are for the shares in that one sale: orange minus means you sold too early, blue plus means selling was a good call.{' '}
          {data && data.prices ? <>A dash means the ticker has no US price, usually because it is no longer listed. <PriceTime prices={data.prices} status={data.status} /> </>
            : 'A dash means there is no price, because you no longer hold that ticker. '}
          "No cost" means you bought before the history starts, so it waits for your old CSV files.
          {range === '5Y' && ' 5 years is incomplete until those files are loaded.'}
          {data && data.splits_unchecked.length > 0 && ` Not checked for stock splits yet, so the change may be off: ${data.splits_unchecked.join(', ')}.`}
        </div>
      </div>
    </Screen>
  )
  return wide ? <div className="split">{list}{shown && <Ticker key={shown + query} symbol={shown} range={range} broker={broker} query={query} />}</div> : list
}

function Ticker({ symbol, range, broker, query }: { symbol: string; range: Range; broker: Broker; query: string }) {
  const [earlier, setEarlier] = useState(0)
  const { data, error } = useApi<History>(`/api/sold/${encodeURIComponent(symbol)}?${query}&earlier=${earlier}`)
  const known = data?.profit !== null
  return (
    <Screen tips={soldTips}>
      <div className="fixed ticker-top">
        <a className="back" href="#/sold">‹ All sold</a>
        <Notice error={error} />
        <div className="title-row"><h1 className="ticker-name grow">{symbol}</h1><div data-tip="Your profit or loss" className={`ticker-total ${tone(data?.profit ?? null)}`}>{data && profitText(data.profit)}</div></div>
        <div className="quiet">{data && `${data.sales} ${data.sales === 1 ? 'sale' : 'sales'}, ${data.earlier && data.events.length ? 'since ' + day(data.events[data.events.length - 1].day) : span(range)}${broker === 'All' ? ', all brokers' : ' at ' + broker}`}</div>
        <div className="cols small gap8"><span className="grow" data-tip="Trade">Trade</span><span className="w72" data-tip="This sale">This sale</span><span className="w80" data-tip="Net so far">Net so far</span></div>
      </div>
      <div className="scroll list">
        {data?.events.map((e, i) => (
          <div key={i} className="event">
            <div className="grow" data-tip="Trade"><div className={e.side === 'B' ? 'dim' : ''}><b>{e.side === 'S' ? 'Sold' : 'Bought'}</b> {shares(e.units)} at {price(e.price)}</div><small>{e.broker}, {day(e.day)}</small></div>
            <span className={`w72 ${tone(e.profit)}`} data-tip="This sale">{e.side === 'S' && profitText(e.profit)}</span>
            <span className={`w80 strong ${known ? tone(e.net) : 'dim'}`} data-tip="Net so far">{known ? signed(e.net) : '–'}</span>
          </div>
        ))}
        {data && data.events.length === 0 && <div className="empty">No trades here in this period.</div>}
        {data?.more && <button type="button" className="pill earlier" disabled={data.earlier !== earlier && !error} onClick={() => setEarlier(data.earlier + 1)}>Show earlier</button>}
        <div className="note">This starts at a buy in each account. Sales before that buy are left out. Profit on each sale assumes your oldest shares were sold first. Reinvested dividends are not listed.</div>
      </div>
    </Screen>
  )
}
