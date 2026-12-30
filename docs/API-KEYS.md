# Getting your keys

Every key goes into the `.env` file in the project folder. `scripts\setup.ps1` makes that file from [.env.example](../.env.example), which lists
every value with a short note.

- Paste each value right after its `=`, with no spaces. If a value has a space or a `#`, put it in 'single quotes'.
- Never put a real key in `.env.example`, a screenshot or an issue. Git ignores `.env`, so your keys stay on your PC.
- After a change, restart the app.

Only SnapTrade is required. Free plans and their limits change, so check each site for the current ones.

## SnapTrade: your accounts (required)

SnapTrade connects to your brokers and lets the app read balances, holdings and trades.

1. Make a [SnapTrade Personal](https://snaptrade.com/personal) account. It's free.
2. In the [dashboard](https://dashboard.snaptrade.com), connect Robinhood, Fidelity or E*Trade. Choose **read-only** if you're asked. You sign in on the
   broker's own page, so this app never sees your broker password.
3. Open the [API key page](https://dashboard.snaptrade.com/api-key) and copy the client ID and the consumer key.

```
SNAPTRADE_CLIENT_ID=your-client-id
SNAPTRADE_CONSUMER_KEY=your-consumer-key
```

A Personal key has no user ID or user secret. SnapTrade's own guide: [Use a Personal API Key](https://docs.snaptrade.com/docs/personal-api-key).

## Finnhub: live prices and company news (free)

Without it, prices only change when the app syncs, and Claude gets no news for its reads.

1. Sign up at [finnhub.io](https://finnhub.io/register).
2. Copy the API key from your [dashboard](https://finnhub.io/dashboard). You don't need a webhook.

```
FINNHUB_API_KEY=your-key
```

The free plan is for personal use. It allows 60 requests a minute and live prices for 50 tickers at a time.

## Tiingo: past prices and stock splits (free)

Without it, margin results, "since sold" history and fallen stocks stay empty.

1. Sign up at [tiingo.com](https://www.tiingo.com).
2. Copy your token from the [API token page](https://www.tiingo.com/account/api/token).

```
TIINGO_API_KEY=your-token
```

The free plan allows 50 requests an hour and 500 tickers a month, so the app loads 45 tickers at a time. Its data is for your own use only.

## Claude: a short read on fallen stocks (optional)

This uses your own Claude plan through Claude Code. There is no API key.

1. Install [Claude Code](https://code.claude.com/docs/en/quickstart).
2. Sign in once on the PC that runs the app:

   ```powershell
   claude auth login
   ```

3. Turn it on:

   ```
   CLAUDE_READS=yes
   ```

The reads count toward your plan's limits, at most 10 a day.

## ntfy: alerts on your phone (optional, free)

1. Install the ntfy app: [iPhone](https://apps.apple.com/us/app/ntfy/id1625396347) or
   [Android](https://play.google.com/store/apps/details?id=io.heckel.ntfy). Allow notifications when it asks.
2. Make a random topic name. Anyone who knows it can read your alerts, so treat it like a password. The app wants at least 16 characters:

   ```powershell
   .venv\Scripts\python -c "import secrets; print('pf-' + secrets.token_hex(12))"
   ```

3. Put it in `.env`, then subscribe to exactly the same name in the ntfy app:

   ```
   NTFY_TOPIC=pf-your-random-name
   ```

4. Send yourself a test:

   ```powershell
   .venv\Scripts\python -m portfolio test-alert
   ```

## Phone access and backups (optional, no keys)

| Value | What to put there |
|---|---|
| `APP_PASSWORD` | A password you make up, at least 10 characters. It protects the app on your phone |
| `PHONE_HOST` | Leave it empty. `scripts\phone.ps1` fills it in after you install [Tailscale](https://tailscale.com/download) |
| `BACKUP_COPY_DIR` | A folder that Google Drive for desktop syncs, for a second copy of each backup |
