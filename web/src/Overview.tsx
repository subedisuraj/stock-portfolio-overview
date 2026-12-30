import type { ReactNode } from 'react'
import { useApi, useSaved, type Overview as Data } from './api.ts'
import { linesFor, place } from './chart.ts'
import { day, percent, signed, span, tone, usd, type Range } from './format.ts'
import { Chevron, Notice, PriceTime, RangeButtons, Screen, useWide } from './shared.tsx'
import { overviewTips } from './tips.ts'

type SectionKey = 'profit' | 'income' | 'cash' | 'margin' | 'robinhood'
const LINE_COLORS: Record<string, string> = { Total: '#6FB5FF', Robinhood: '#6FB5FF', Fidelity: '#F2C94C', 'E*Trade': '#C9A2FF' }

export function Overview() {
  const [range, setRange] = useSaved<Range>('overview.range', 'YTD')
  const [open, setOpen] = useSaved<Partial<Record<SectionKey, boolean>>>('overview.open', { profit: true, robinhood: true })
  const [profitRow, setProfitRow] = useSaved<string | null>('overview.profitRow', null)
  const [incomeRow, setIncomeRow] = useSaved<string | null>('overview.incomeRow', null)
  const [byBroker, setByBroker] = useSaved('overview.byBroker', false)
  const wide = useWide()
  const { data, error } = useApi<Data>(`/api/overview?range=${range}`)
  if (!data) return <Screen tips={{}}><div className="scroll"><Notice error={error} />{!error && <p className="loading">Loading…</p>}</div></Screen>

  const accounts = data.accounts
  const on = accounts.filter((a) => a.on)
  const sum = (f: (b: Data['brokers'][number]) => number | null) => data.brokers.reduce((t, b) => t + (f(b) ?? 0), 0)
  const period = span(data.range)
  const m = data.margin, r = m.results
  const cost = m.interest + m.gold
  const rates = m.rate_tiers.map((t) => t.rate), low = Math.min(...rates).toFixed(1), high = Math.max(...rates).toFixed(1)
  const net = r ? r.gain - cost : null
  const roi = r && net !== null && r.average ? net / r.average : null
  const isOpen = (key: SectionKey) => open[key] ?? wide        // a PC has room for everything
  const section = (key: SectionKey, title: string, closed: ReactNode, opened: string, body: ReactNode) => (
    <Section title={title} open={isOpen(key)} note={isOpen(key) ? opened : closed} toggle={() => setOpen((o) => ({ ...o, [key]: !(o[key] ?? wide) }))}>{body}</Section>
  )
  const toggle = (now: string | null, name: string) => (now === name ? null : name)

  return (
    <Screen tips={overviewTips(m.rate_tiers)}>
      <div className="scroll overview">
        <Notice status={data.status} prices={data.prices} error={error} />
        <div className="top">
          <div className="top-row">
            <span className="quiet">Total value{on.length < accounts.length && `, ${on.length} of ${accounts.length} accounts`}</span>
            <a className="pill settings-button" href="#/settings"><Gear />Settings</a>
          </div>
          <h1 data-tip="Total value" className="total">{usd(on.reduce((t, a) => t + a.value, 0))}</h1>
          <div className="quiet">{wide ? 'Right-click' : 'Hold'} any number to see what it means.</div>
        </div>
        <Chart data={data} accounts={accounts} byBroker={byBroker} setByBroker={setByBroker} />
        <RangeButtons value={range} pick={setRange} />
        {data.range === '5Y' && <div className="note five">5 years is incomplete. Older Fidelity and E*Trade trades need your CSV files.</div>}

        <div className="column">
        {section('profit', 'Profit', <b className={tone(sum((b) => b.realized))}>{signed(sum((b) => b.realized))}</b>, period, <>
          <div className="cols small"><span className="col" data-tip="Realized profit">Realized</span><span className="col" data-tip="Unrealized profit">Unrealized</span></div>
          {data.brokers.map((b) => (
            <div key={b.name} className="line">
              <button type="button" className="row r50" aria-expanded={profitRow === b.name} onClick={() => setProfitRow(toggle(profitRow, b.name))}>
                <span className="grow medium">{b.name}</span>
                <span className={`col strong ${tone(b.realized)}`} data-tip="Realized profit">{signed(b.realized)}</span>
                <span className={`col ${tone(b.unrealized)}`} data-tip="Unrealized profit">{signed(b.unrealized)}</span>
              </button>
              {profitRow === b.name && <Box rows={[
                ['Short-term', signed(b.short)], ['Long-term', signed(b.long)],
                ...(b.name === 'Robinhood' ? [['Made with your own cash', r ? signed(r.own_cash) : '–'], ['Margin interest and Gold fees', signed(-cost)]] as [string, string][] : []),
                ...(b.no_cost_sales ? [['Sales left out, no cost on file', String(b.no_cost_sales)]] as [string, string][] : []),
              ]} />}
            </div>
          ))}
          <div className="line row r46 strong">
            <span className="grow">Total</span>
            <span className={`col ${tone(sum((b) => b.realized))}`} data-tip="Realized profit">{signed(sum((b) => b.realized))}</span>
            <span className={`col ${tone(sum((b) => b.unrealized))}`} data-tip="Unrealized profit">{signed(sum((b) => b.unrealized))}</span>
          </div>
          {data.skipped_no_price.length > 0 && <div className="note">Unrealized leaves out {data.skipped_no_price.join(', ')}, which has no price.</div>}
        </>)}

        {section('income', 'Dividends and interest', usd(sum((b) => b.income)), period, data.brokers.map((b) => (
          <div key={b.name} className="line">
            <button type="button" className="row r46" aria-expanded={incomeRow === b.name} onClick={() => setIncomeRow(toggle(incomeRow, b.name))}>
              <span className="grow medium">{b.name}</span><span>{usd(b.income)}</span>
            </button>
            {incomeRow === b.name && <Box rows={b.income_rows.map((x) => [x.label, usd(x.value)])} />}
          </div>
        )))}

        {section('cash', 'Cash available', usd(sum((b) => b.cash)), 'today', data.brokers.map((b) => (
          <div key={b.name} className="line row r44" data-tip="Cash available"><span className="grow">{b.name}</span><span>{usd(b.cash)}</span></div>
        )))}

        </div>
        <div className="column">
        {section('margin', 'Margin', roi === null ? <span className="dim">–</span> : <span className={tone(net)}>{percent(roi)} net ROI</span>, period, <>
          <div className="line">
            <button type="button" className="row r48 gap" aria-expanded={!!open.robinhood} onClick={() => setOpen((o) => ({ ...o, robinhood: !o.robinhood }))}>
              <Chevron open={!!open.robinhood} /><span className="grow strong">Robinhood</span>
              {!open.robinhood && roi !== null && <span className={tone(net)}>{percent(roi)} net ROI</span>}
            </button>
            {open.robinhood && (
              <div className="margin">
                <Big tip="Gross margin ROI" sub="Before interest and fees" value={percent(r && r.average ? r.gain / r.average : null)} tone={r ? tone(r.gain) : 'dim'} />
                <Big tip="Interest and fees" sub="Cost over this period" value={percent(r && r.average ? -cost / r.average : null)} tone={r ? 'loss' : 'dim'} />
                <Big tip="Net margin ROI" sub="What you kept, on what you borrowed" value={percent(roi)} tone={tone(net)} main />
                <Big tip="Payback multiple" sub="Profit per $1 of interest and fees" value={net !== null && cost ? `${net < 0 ? '−' : ''}${Math.abs(net / cost).toFixed(1)}x` : '–'} tone={tone(net)} main />
                <Item tip="Rate you paid, per year" value={r && r.average && r.days ? `about ${((m.interest / r.average) * 36500 / r.days).toFixed(1)}%` : '–'} />
                <Item tip="Rate now, per year" value={low === high ? `${low}%` : `${low}% to ${high}%`} />
                <Item tip="Average borrowed" value={usd(r ? r.average : null)} />
                <Item tip="Most borrowed" value={usd(r ? r.most : null)} />
                <Item tip="Profit made with margin" value={signed(r ? r.gain : null)} />
                <Item tip="Interest paid" value={signed(-m.interest)} />
                <Item tip="Gold fees" value={signed(-m.gold)} />
                <Item tip="Left after costs" value={<span className={tone(net)}>{signed(net)}</span>} strong />
                <Item tip="Borrowed right now" value={usd(m.borrowed_now)} />
                <Item tip="Buying power, cash included" value={usd(m.buying_power)} />
                <div className="note">An estimate from your trade history. Margin gets the gain from the day you buy until you sell or your balance is back to zero. After that, it counts as your cash.
                  {r && r.no_price.length > 0 && ` Left out, no past price yet: ${r.no_price.join(', ')}.`}</div>
              </div>
            )}
          </div>
          <div className="line row r48 indent"><span className="grow strong">Fidelity</span><span className="quiet15">No margin loan</span></div>
          <div className="line row r48 indent"><span className="grow strong">E*Trade</span><span className="quiet15">Cash account</span></div>
        </>)}
        </div>
      </div>
    </Screen>
  )
}

function Section({ title, open, note, toggle, children }: { title: string; open: boolean; note: ReactNode; toggle: () => void; children: ReactNode }) {
  const wide = useWide()
  return (
    <section>
      <h2><button type="button" data-tip={title} aria-expanded={open} onClick={(e) => {
        const el = e.currentTarget.closest('section')!, box = el.closest('.scroll')!
        toggle()
        // When a section opens, bring its heading to the top so what just opened is in view.
        if (!open && !wide) setTimeout(() => { box.scrollTop = el.offsetTop - (box as HTMLElement).offsetTop - 8 }, 60)
      }}>
        <Chevron open={open} /><span className="grow">{title}</span><span className={`section-note ${open ? 'dim' : ''}`}>{note}</span>
      </button></h2>
      {open && children}
    </section>
  )
}

const Box = ({ rows }: { rows: [string, string][] }) => (
  <div className="box">
    {rows.length ? rows.map(([k, v]) => <div key={k} data-tip={k}><span className="dim">{k}</span><span>{v}</span></div>) : <div className="dim">Nothing in this period.</div>}
  </div>
)

const Big = ({ tip, sub, value, tone, main }: { tip: string; sub: string; value: string; tone: string; main?: boolean }) => (
  <div data-tip={tip} className={`big ${main ? 'main' : ''}`}><div className="grow"><div className="big-name">{tip}</div><div className="small dim">{sub}</div></div><div className={`big-value ${tone}`}>{value}</div></div>
)

const Item = ({ tip, value, strong }: { tip: string; value: ReactNode; strong?: boolean }) => (
  <div data-tip={tip} className={`line row r44 ${strong ? 'strong' : ''}`}><span className="grow">{tip}</span><span>{value}</span></div>
)

function Chart({ data, accounts, byBroker, setByBroker }: { data: Data; accounts: Data['accounts']; byBroker: boolean; setByBroker: (v: boolean) => void }) {
  const [w, h] = useWide() ? [1000, 170] : [350, 96]
  const lines = data.history.length ? place(linesFor(data.history, accounts, byBroker), w, h) : []
  const days = data.history.length
  return (
    <div className="chart">
      <svg data-tip="Net worth chart" viewBox={`0 0 ${w} ${h}`} role="img" aria-label={`Net worth, ${days} ${days === 1 ? 'day' : 'days'} saved`}>
        <path d={`M0 ${h - 0.5}H${w}`} stroke="#2A3540" />
        {lines.map(({ name, points }) => points.length > 0 && (
          <g key={name} stroke={LINE_COLORS[name]} fill="none">
            {points.length > 1 && <path d={'M' + points.map((p) => `${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join('L')} strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />}
            <circle cx={points.at(-1)!.x} cy={points.at(-1)!.y} r="4" fill={LINE_COLORS[name]} stroke="none" />
          </g>
        ))}
      </svg>
      <div className="chart-foot">
        <span className="small dim">
          <PriceTime prices={data.prices} status={data.status} />{' '}
          {days === 0 ? 'No daily totals saved in this period.' : days === 1 ? `History starts ${day(data.history[0].day)}.` : `Since ${day(data.history[0].day)}.`}
        </span>
        <button type="button" className="link small" aria-pressed={byBroker} onClick={() => setByBroker(!byBroker)}>{byBroker ? 'One line' : 'By broker'}</button>
      </div>
      {byBroker && <div className="legend small dim">{lines.map((l) => <span key={l.name}><i style={{ background: LINE_COLORS[l.name] }} />{l.name}</span>)}</div>}
    </div>
  )
}

const Gear = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <circle cx="12" cy="12" r="3" />
    <path d="M19.4 15a1.650 1.650 0 0 0 .33 1.820l.06.06a2 2 0 1 1-2.830 2.830l-.06-.06a1.650 1.650 0 0 0-1.820-.33 1.650 1.650 0 0 0-1 1.510V21a2 2 0 0 1-4 0v-.09A1.650 1.650 0 0 0 9 19.400a1.650 1.650 0 0 0-1.820.33l-.06.06a2 2 0 1 1-2.830-2.830l.06-.06a1.650 1.650 0 0 0 .33-1.820 1.650 1.650 0 0 0-1.510-1H3a2 2 0 0 1 0-4h.09A1.650 1.650 0 0 0 4.600 9a1.650 1.650 0 0 0-.33-1.820l-.06-.06a2 2 0 1 1 2.830-2.830l.06.06a1.650 1.650 0 0 0 1.820.33H9a1.650 1.650 0 0 0 1-1.510V3a2 2 0 0 1 4 0v.09a1.650 1.650 0 0 0 1 1.510 1.650 1.650 0 0 0 1.820-.33l.06-.06a2 2 0 1 1 2.830 2.830l-.06.06a1.650 1.650 0 0 0-.33 1.820V9a1.650 1.650 0 0 0 1.510 1H21a2 2 0 0 1 0 4h-.09a1.650 1.650 0 0 0-1.510 1z" />
  </svg>
)
