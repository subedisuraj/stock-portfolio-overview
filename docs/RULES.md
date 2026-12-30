# How the numbers are worked out

Raw transactions are never edited. Everything below is calculated from them, so a fix only needs `python -m portfolio rebuild`.
Money is kept as decimal text, never as floating point.

## Dates and ranges

- Ranges count back from today in calendar days: 3M = 92, 6M = 183, 1Y = 365, 2Y = 730, 5Y = 1,826. YTD starts January 1.
- SnapTrade's times are UTC. A time with a real time of day is converted to `TIMEZONE` before the date is taken. Exactly midnight, UTC or
  Eastern, means a date without a time and keeps that date.
- Each sync reads the last 30 days again to pick up corrections. A second sync on the same day adds nothing.

## Realized profit

- The Sold tab starts each ticker at its first buy in the chosen period, separately for each account. Sales before that are left out there, but still count in the realized profit on the Overview. "Show earlier" in a ticker's history goes back a year at a time, again starting at a buy.
- First in, first out, separately for each account. Buys, reinvested dividends and stock awards create lots. Sales use them up.
- All fills of one ticker, account, day and side count as one trade at the average price.
- Options, crypto and money market moves are left out.
- A sale with no cost on file shows "No cost" and is left out of totals. It is never treated as free.
- Long-term means held for more than one year.
- Stock splits come from Tiingo and adjust older trades. Known renames are in `portfolio/rebuild.py`.

## Unrealized profit and total value

- Price now minus cost, times shares. A 401(k) and an ESPP have no usable cost, so only their total value counts.
- Total value is the last synced balance, moved by what live prices did to the holdings since. Only stocks and ETFs take a live price.

## Margin

1. The daily cash balance is rebuilt backward from the newest saved one. Balances saved on their own days win. Below zero is a loan.
2. A day's buys use up that day's cash and receipts first. The rest is borrowed, spread evenly over that day's buys.
3. A loan is open until the shares are sold or the balance is back to zero, whichever comes first.
4. Margin's gain is the price change while the loan was open, times the borrowed part. It counts on the day the loan ended.
5. Own cash is realized profit minus margin's part of those same sales.

| Number | Formula |
|---|---|
| Average borrowed | Average loan on days with a loan above $100 |
| Gross margin ROI | Margin's gain / average borrowed |
| Net margin ROI | (Margin's gain - interest - Gold fees) / average borrowed |
| Payback multiple | (Margin's gain - interest - Gold fees) / (interest + Gold fees) |
| Rate you paid, per year | Interest / average borrowed x 365 / days with a loan |

## Possible wash sales

- A sale at a loss is listed when the same ticker was bought within 30 days before or after, in any account at any broker.
- Reinvested dividends, stock awards and ESPP purchases count as buys. Buys in an IRA are marked, because the tax result can differ.
- The buy that created the sold shares doesn't count, unless some of its shares were still held after the sale.
- Losses inside an IRA, 401(k) or HSA are not listed.
- It shows this year, and last year too until the end of April. It only points sales out. Ask a tax preparer.

## Fallen stocks

- Every ticker traded in the last 2 years is compared with its highest close of the past year, adjusted for splits.
- Past the drop limit, Finnhub's news from the last 30 days goes to Claude, which writes a short read and picks *possible buy*, *wait* or *avoid*.
  At most 10 are read each day, and the rest wait for the next days.
- All reads are saved in Alerts. Only a *possible buy* is pushed.
- A ticker comes back after it falls another 10 points or after 30 days.

## CSV imports

- Fidelity and E*Trade history files work. Rows already on file are dropped, matched on account, date, ticker, type, shares and amount.
- Rows from days the broker connection already covers are left out, because rounding could make one trade look like two.
- Actions the app doesn't know are listed in the preview and not saved.
