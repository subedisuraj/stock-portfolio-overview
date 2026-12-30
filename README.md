# Stock portfolio overview

One private, read-only dashboard over your Robinhood, Fidelity and E*Trade accounts. It runs on your own Windows PC and opens on your
phone. It never places trades.

<p>
<img src="mockup/1-overview.png" width="24%" alt="Overview with total value, chart and profit by broker">
<img src="mockup/4-sold.png" width="24%" alt="Sold tickers and how they moved since">
<img src="mockup/6-holdings.png" width="24%" alt="Holdings with days until long-term">
<img src="mockup/7-alerts.png" width="24%" alt="Fallen stocks and possible wash sales">
</p>

Every number in these pictures is made up, and so are the companies.

- **Overview:** total value, net worth over time, realized and unrealized profit, dividends, cash, and what margin cost and earned.
- **Sold:** what you made on each ticker, and what the price did after you sold.
- **Holdings:** everything you own across brokers, days until long-term, and how much rides on each one.
- **Alerts:** possible wash sales across brokers, and stocks that fell a lot with a short second opinion from Claude.

Hold any number for half a second to see what it means. On a PC, right-click it.

## Try it without any keys

You need Windows, Python 3.12 and Node 22 or newer. In PowerShell, in this folder:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts\demo.ps1
```

Then open http://127.0.0.1:8789. This is a made-up portfolio.

## Set it up with your own accounts

1. Run `scripts\setup.ps1` if you haven't. It creates `.env` from `.env.example`.
2. Fill in `.env`. The file says where to get each value. Only the two SnapTrade keys are needed. The rest add prices, alerts, phone access and backups.
3. Run `scripts\step1.ps1`. It syncs twice, checks the result, and adds a daily sync at 6:30 PM to Task Scheduler.
4. Run `scripts\run.ps1` and open http://127.0.0.1:8787.

Past prices arrive 45 tickers at a time because of Tiingo's free limit. The daily sync does this by itself, or run `python -m portfolio prices` once an hour.

### On your phone

1. Install Tailscale on the PC and the phone, sign in to both, and turn on HTTPS in Tailscale.
2. Set `APP_PASSWORD` in `.env`.
3. Run `scripts\phone.ps1` in PowerShell opened as administrator. The app then starts with the PC, and only your own devices can reach it.
4. Open the address it prints on the phone, then add it to the Home Screen.

After changing `.env` or anything in `portfolio\`, restart the app:

```powershell
Stop-ScheduledTask -TaskName "PortfolioApp Server"; Start-Sleep 3; Start-ScheduledTask -TaskName "PortfolioApp Server"
```

To take it off the phone, run `tailscale serve --https=8787 off`.

### Alerts

Set `CLAUDE_READS=yes` and `NTFY_TOPIC` in `.env`, and subscribe to the same topic in the ntfy app. Then test it:

```powershell
.venv\Scripts\python -m portfolio test-alert
```

Without them, the Alerts tab still shows fallen stocks and possible wash sales. Claude's reads go through the Claude Agent SDK with your own
Claude Code sign-in on this PC (`claude auth login`), so they count toward your Claude plan and need no API key. Claude runs with every tool
turned off. The model name is the `claude_model` row in the `settings` table.

### Older history and backups

- SnapTrade only goes back so far at some brokers. In the app, Settings > Older history adds Fidelity and E*Trade CSV files, and downloads all trades.
- A backup is made after every sync, and the last 30 days are kept. Set `BACKUP_COPY_DIR` for a second copy in Google Drive. If Drive isn't there,
  the next run catches up.

```powershell
.venv\Scripts\python -m portfolio restore --check
```

This restores the newest backup into a throwaway copy and compares every total with the live data. To really restore, run `restore` with the
file and `--yes`. The data that was there before is kept.

## Privacy and security

- The app only answers on `127.0.0.1`. The phone reaches it through your private Tailscale network. Requests from Tailscale Funnel are refused.
- With a password set, everything needs sign-in. It locks after 15 minutes away, and wrong passwords start a wait.
- Data stays in `%LOCALAPPDATA%\PortfolioApp`, outside this folder. The log holds counts, never keys, balances or raw responses.
- Claude gets the ticker, the price move and public news. ntfy gets the ticker, the percentage and the verdict. Neither gets a balance, holding or share count.
- The app has no code for placing trades. Keep the SnapTrade connections read-only as well.
- Turn on disk encryption. The database holds a full financial history.
- Git ignores `.env`, databases, backups, `private/` and `tests/private/`. Keep real figures there and nowhere else.

## Commands

Run them as `.venv\Scripts\python -m portfolio <command>`.

| Command | What it does |
|---|---|
| `sync`, `sync --full` | Sync now, or read all history again |
| `status`, `accounts`, `report` | Recent runs, stored accounts, profit by broker |
| `prices` | Past closes and splits, 45 tickers a run |
| `rebuild` | Work everything out again from raw transactions |
| `import-csv FILE` | Preview an older history file. Add `--save` to keep it |
| `backup`, `restore` | Back up now, or check and restore a backup |
| `alerts`, `test-alert` | Check for fallen stocks now, or send a test message |
| `connect` | A link for connecting another broker |
| `demo` | The made-up portfolio |

## For developers

- `portfolio/` is the Python side: `sync` saves raw data, `calc`, `margin` and `wash` work out results, `views` shapes each screen, `server` serves them.
- `web/src/` is the React app. Rebuild it with `scripts\build-web.ps1`. Windows at least 960 px wide get the PC view.
- [docs/RULES.md](docs/RULES.md) explains every calculation. `mockup/` has pictures of the demo and the design sources, which open in Claude's design canvas.
- `scripts\preview.ps1` serves a throwaway copy of your real database on port 8788.

```powershell
.venv\Scripts\python -m pytest
```

```powershell
npm test --prefix web
```

Tests use made-up numbers and never go on the network.

This is a personal project, not financial or tax advice. Released under the [MIT License](LICENSE).
