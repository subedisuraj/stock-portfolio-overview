const MINUS = '−'
const whole = (n: number) => Math.round(Math.abs(n)).toLocaleString('en-US')

/** $1,234 */
export const usd = (n: number | null) => (n === null ? '–' : (Math.round(n) < 0 ? MINUS : '') + '$' + whole(n))

/** +$1,234 or −$1,234. Zero has no sign. */
export const signed = (n: number | null) => {
  if (n === null) return '–'
  if (Math.round(n) === 0) return '$0'
  return (n < 0 ? MINUS : '+') + '$' + whole(n)
}

/** $123.45 */
export const price = (n: number | null) =>
  n === null ? '–' : '$' + n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

/** Takes a fraction: 0.07 is +7.0%. From 100% up there is no room, or need, for a decimal. */
export const percent = (n: number | null) =>
  n === null ? '–' : (n < 0 ? MINUS : '+') + Math.abs(n * 100).toFixed(Math.abs(n) >= 0.9995 ? 0 : 1) + '%'

export const shares = (n: number) => n < 0.01 ? 'under 0.01' : n.toLocaleString('en-US', { maximumFractionDigits: 2 })
export const shareCount = (n: number) => shares(n) + (n === 1 ? ' share' : ' shares')

/** Dec 15, or Dec 15, 2025 for another year */
export const day = (iso: string, thisYear = new Date().getFullYear()) =>
  new Date(iso + 'T12:00:00').toLocaleDateString('en-US', {
    month: 'short', day: 'numeric', ...(iso.startsWith(String(thisYear)) ? {} : { year: 'numeric' }),
  })

export const when = (iso: string) =>
  new Date(iso).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })

export const tone = (n: number | null) => (n === null || Math.round(n) === 0 ? 'dim' : n < 0 ? 'loss' : 'gain')

export const RANGES = ['3M', '6M', 'YTD', '1Y', '2Y', '5Y'] as const
export type Range = (typeof RANGES)[number]

export const span = (r: Range, year = new Date().getFullYear()) =>
  ({ '3M': 'last 3 months', '6M': 'last 6 months', YTD: `${year} so far`, '1Y': 'last 12 months', '2Y': 'last 2 years', '5Y': 'last 5 years' })[r]
