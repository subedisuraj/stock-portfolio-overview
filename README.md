# Stock portfolio overview

One private, read-only dashboard over your Robinhood, Fidelity and E*Trade accounts. It runs on your own Windows PC and opens on your
phone. It never places trades.

<table><tr>
<td align="center" valign="top"><img src="mockup/1-overview.png" alt="Overview"><br>Overview</td>
<td align="center" valign="top"><img src="mockup/2-overview-margin-open.png" alt="Margin, opened up"><br>Margin, opened up</td>
<td align="center" valign="top"><img src="mockup/3-hold-to-explain.png" alt="Hold to explain"><br>Hold to explain</td>
</tr><tr>
<td align="center" valign="top"><img src="mockup/4-sold.png" alt="Sold"><br>Sold</td>
<td align="center" valign="top"><img src="mockup/5-sold-ticker-history.png" alt="History of one ticker"><br>History of one ticker</td>
<td align="center" valign="top"><img src="mockup/6-holdings.png" alt="Holdings"><br>Holdings</td>
</tr><tr>
<td align="center" valign="top"><img src="mockup/7-alerts.png" alt="Alerts"><br>Alerts</td>
<td align="center" valign="top" colspan="2"><img src="mockup/8-pc-view.png" alt="PC view"><br>On a PC</td>
</tr></table>

The tickers in these pictures are real, but every price, trade and amount is made up. Nothing here says anything about the real companies.

- **Overview:** total value, net worth over time, realized and unrealized profit, dividends, cash, and what margin cost and earned.
- **Sold:** what you made on each ticker, and what the price did after you sold.
- **Holdings:** everything you own across brokers, days until long-term, and how much rides on each one.
- **Alerts:** possible wash sales across brokers, and stocks that fell a lot with a short second opinion from Claude.

Hold any number for half a second to see what it means. On a PC, right-click it.

## Before you start

You need a Windows PC and these three free programs:

| Program | Why | Get it |
|---|---|---|
| Git | Downloads the code | https://git-scm.com/download/win |
| Python 3.12 | Runs the app. Tick "Add python.exe to PATH" in the installer | https://www.python.org/downloads |
| Node 22 or newer | Builds the screens | https://nodejs.org |

Every command below goes into PowerShell, in the project folder.

## Try it with made-up data (no accounts, no keys)

1. Download the code and go into its folder:

   ```powershell
   git clone https://github.com/subedisuraj/stock-portfolio-overview.git
   cd stock-portfolio-overview
   ```

2. Install what it needs. This takes a few minutes and happens once:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
   ```

3. Start the demo, then open http://127.0.0.1:8789:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\demo.ps1
   ```

Press Ctrl+C in PowerShell to stop it.

## Set it up with your own accounts

1. **Connect your brokers.** Make a Personal account at [SnapTrade](https://dashboard.snaptrade.com), connect Robinhood, Fidelity or E*Trade
   there as read-only, and copy your client ID and consumer key from its API key page.

2. **Fill in `.env`.** Setup made this file for you. Open it and paste each value right after its `=`.
   **[Getting your keys](docs/API-KEYS.md)** shows where to get each one, step by step:

   ```powershell
   notepad .env
   ```

   | Value | Needed? | What it adds |
   |---|---|---|
   | `SNAPTRADE_CLIENT_ID`, `SNAPTRADE_CONSUMER_KEY` | **Yes** | Your accounts, holdings and trades |
   | `FINNHUB_API_KEY` | Recommended, free | Live prices, and company news for alerts |
   | `TIINGO_API_KEY` | Recommended, free | Past prices and splits, for margin and alerts |
   | `APP_PASSWORD`, `PHONE_HOST` | For the phone | See [On your phone](#on-your-phone) |
   | `CLAUDE_READS`, `NTFY_TOPIC` | For alerts | See [Alerts](#alerts) |
   | `BACKUP_COPY_DIR` | Optional | A second backup in Google Drive |

   `.env` stays on your PC. Git ignores it, so your keys are never uploaded.

3. **Load your data.** This reads your accounts twice to check that nothing is counted double, and sets up a daily sync at 6:30 PM. Open PowerShell
   as administrator for this one, because Windows asks for that to add a daily task:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\step1.ps1
   ```

   Its third check says WAITING until the daily sync has run on a second day. That is normal.

4. **Open the app** at http://127.0.0.1:8787 after starting it:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\run.ps1
   ```

Past prices arrive 45 tickers at a time because of Tiingo's free limit, so margin and alerts can take a few days to fill in. The daily sync does
this by itself. To go faster, run `.venv\Scripts\python -m portfolio prices` once an hour.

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

## If something goes wrong

| What you see | What to do |
|---|---|
| "python" or "npm" is not recognized | Install it from the table at the top, then open a new PowerShell window |
| "SnapTrade keys are missing" | Fill in the two SnapTrade values in `.env` and save the file |
| "Access is denied" when adding a scheduled task | Open PowerShell as administrator and run the script again |
| An account is missing | Check that it's connected in SnapTrade, then run `.venv\Scripts\python -m portfolio sync` |
| A change in `.env` does nothing | Restart the app |
| A test alert doesn't show up | The topic in the ntfy app must match `NTFY_TOPIC` exactly, and the phone must allow notifications for ntfy |
| The phone can't open the app | Check that the PC is on and awake, and that Tailscale is connected on both |

The log is in `%LOCALAPPDATA%\PortfolioApp\logs`. It holds no keys or balances.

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
- [docs/RULES.md](docs/RULES.md) explains every calculation. [mockup/](mockup) has every picture above and the design files behind the screens (`.dc.html`, for Claude's design canvas).
- `scripts\preview.ps1` serves a throwaway copy of your real database on port 8788.

```powershell
.venv\Scripts\python -m pytest
```

```powershell
npm test --prefix web
```

Tests use made-up numbers and never go on the network.

This is a personal project, not financial or tax advice. Released under the [MIT License](LICENSE).
