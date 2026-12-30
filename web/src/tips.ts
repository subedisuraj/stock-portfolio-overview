import type { Tier } from './api.ts'

// Rates and limits come from Settings.
const overview: Record<string, string> = {
  "Total value": "Everything in the accounts you have switched on, added together at current prices. Choose which ones count in Settings.",
  "Net worth chart": "Your total value over time, from the total the app saves each day.",
  "Time range": "Picks the period for profit, dividends and margin. YTD means since January 1. Total value, unrealized profit and cash always show today.",
  "Profit": "What you made or lost at each broker. Tap a broker for its breakdown.",
  "Realized profit": "Money you actually made or lost by selling: what you sold for, minus what you paid. Assumes your oldest shares sell first.",
  "Unrealized profit": "Gain or loss on shares you still hold, at current prices. It changes every day and only becomes real when you sell.",
  "Short-term": "Profit on shares you held for one year or less. In the US this is usually taxed like regular income.",
  "Long-term": "Profit on shares you held for more than one year. In the US this usually gets a lower tax rate.",
  "Made with your own cash": "The part of Robinhood's realized profit that did not come from borrowed money.",
  "Margin interest and Gold fees": "What Robinhood charged you to borrow, plus the Gold subscription. It is not taken out of the profit shown above.",
  "Sales left out, no cost on file": "Sales where the data does not show what you paid, so profit can't be worked out. Loading your old CSV files fixes this.",
  "Dividends and interest": "Cash paid to you by your holdings and your cash balance. It is separate from trading profit.",
  "Dividends": "Cash that companies and funds paid you for holding their shares.",
  "Interest": "Interest earned on uninvested cash and stock lending.",
  "Individual": "Dividends and interest in your main Fidelity brokerage account.",
  "HSA": "Dividends and interest in your health savings account.",
  "Rollover IRA": "Dividends and interest in your retirement account. Fund capital gains payouts are not included.",
  "Cash management": "Dividends and interest in your Fidelity cash account.",
  "Cash available": "Cash you can use right now at each broker. Fidelity's is held in a money market fund.",
  "Margin": "Money borrowed from a broker to buy stocks. This shows what it cost and what it earned.",
  "Gross margin ROI": "Profit made with borrowed money, divided by your average loan. Before interest and fees.",
  "Interest and fees": "What borrowing cost in this time range, as a share of your average loan. Lower than the yearly rate when the loan was not open all year.",
  "Net margin ROI": "Gross margin ROI minus interest and fees. This is the one to judge margin by. It covers the time range you picked and is not a yearly rate.",
  "Payback multiple": "Profit left after costs for every $1 of interest and fees. 7.0x means $7 of profit per $1 paid. It does not show risk: you still owe the whole loan if stocks fall.",
  "Rate you paid, per year": "Your interest charges turned into a yearly rate. An estimate from your actual charges.",
  "Average borrowed": "Your average loan, counting only the days you had one.",
  "Most borrowed": "The biggest your loan got in this time range.",
  "Profit made with margin": "Gains on shares bought with borrowed money, from the day you bought until you sold or your balance was back to zero.",
  "Interest paid": "Interest Robinhood charged you in this time range.",
  "Gold fees": "Your Robinhood Gold subscription.",
  "Left after costs": "Profit made with margin, minus interest and Gold fees.",
  "Borrowed right now": "Your margin loan today.",
  "Buying power, cash included": "The most you could buy at Robinhood today, using your cash plus borrowed money."
}

export const overviewTips = (tiers: Tier[]) => {
  const parts = tiers.map((t) => `${t.rate}% up to $${t.up_to >= 1e6 ? `${t.up_to / 1e6} million` : t.up_to.toLocaleString('en-US')}`)
  const list = parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts.at(-1)}` : parts[0]
  return { ...overview, 'Rate now, per year': `What Robinhood charges on new loans. ${list}. It moves when the Fed changes rates.` }
}

export const soldTips: Record<string, string> = {
  "Time range": "Shows tickers you sold in this period. YTD means since January 1.",
  "Broker": "Show sales from one broker, or all of them together.",
  "Total profit": "Realized profit from the sales listed here. Sales before a ticker's first buy in this time range, and sales with no cost on file, are left out.",
  "Ticker": "A stock or fund you sold, with the broker, date and number of shares for the sale being shown. Tap a row for its full history. Tap the heading to sort by name.",
  "Last sold at": "Top: the price per share in your most recent sale in this time range. Below: the price now. Tap the heading to switch to your first sale.",
  "Change since": "Top: how far the price has moved since that sale. Below: what that means for the shares you sold. Orange minus is profit you missed by selling early. Blue plus is money you saved by selling.",
  "Your profit or loss": "What you actually made or lost on this ticker, across its sales since the first buy shown.",
  "Trade": "Each buy and sell of this ticker, newest first.",
  "This sale": "Profit or loss on that one sale. Buys have none.",
  "Net so far": "Running total. It starts at zero with the first buy shown and adds each sale."
}

const holdings: Record<string, string> = {
  "Broker": "Show holdings at one broker, or all of them together.",
  "Ticker": "A stock or fund you own now. The days are how long until it counts as long-term, meaning held for more than a year, which usually means a lower tax rate. A plus means some shares need longer.",
  "Value": "What your shares are worth at the current price.",
  "Gain": "Unrealized profit or loss: what the shares are worth now, minus what you paid."
}

export const holdingsTips = (yellow: number, red: number) => ({
  ...holdings,
  'Of total': `This holding as a share of your whole portfolio, including your 401(k). Yellow is over ${yellow}% and red is over ${red}%. A high number means a lot is riding on one holding.`,
})

export const alertsTips: Record<string, string> = {
  "Beaten down": "Tickers you have traded that dropped past your limit, measured from their highest close in the past year.",
  "Drop limit": "How far a stock has to fall before you get an alert.",
  "Claude's read": "Claude looks at why the stock fell and gives an opinion. Use it as a second opinion, not a reason to buy on its own.",
  "Possible wash sales": "You sold at a loss and bought the same thing within 30 days before or after. You usually can't deduct that loss right away. The amount is the loss at stake. Check with your tax preparer.",
}
