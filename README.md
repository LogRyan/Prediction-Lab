# Prediction Lab

**A desktop prediction-market research lab for paper trading and strategy experiments.**

Prediction Lab streams public Polymarket order-book data and Coinbase spot-price proxies, estimates probabilities, simulates entries and exits against observed depth, and records decisions and outcomes in a local SQLite journal. Version **5.2** adds storage optimization and an opt-in value-aware policy; the 5.1 strategy remains the baseline.

> **Paper trading only.** No real-money orders, wallet connections, deposits, exchange credentials, or signing. Experimental strategies are not validated as profitable.

## Quick start — Windows

Requirements: Git (for cloning and updating), Python 3.10+ with Tk/Tcl, and internet access for public feeds and dependency installation.

Open Command Prompt or PowerShell:

```powershell
git clone https://github.com/LogRyan/Prediction-Lab.git
cd Prediction-Lab
.\Run.cmd
```

Or download the repository using **Code → Download ZIP**, extract it, and double-click **Run.cmd**.

Run.cmd creates a local virtual environment on first launch, installs the pinned dependency, and opens the application. Subsequent launches reuse that environment unless requirements change. The engine starts paused. Select a paper session, check **System health**, then select **Start / Apply** when ready.

### Update and launch

Close all Prediction Lab windows first, then double-click **Update.cmd** in a Git clone. This performs a safe, fast-forward-only pull and launches the updated app. It will stop if Git reports an error or local branch history has diverged.

Alternatively:

```powershell
git pull --ff-only
.\Run.cmd
```

### Install as a desktop app

Double-click **Install.cmd** to copy the source into your local application directory, create desktop and Start menu shortcuts, and back up any existing paper journal. After a Git update you can run Install.cmd again to refresh the installed copy, or use Run.cmd directly from the clone.

### Data and privacy

- Windows journal: `%LOCALAPPDATA%\PredictionLab\journal.sqlite3`
- Windows launcher log: `%LOCALAPPDATA%\PredictionLab\launch.log`
- The journal is outside the Git repository, so normal updates do not overwrite paper wallet history.
- Use **Backup database** in the application before making major changes. The installer also makes a SQLite backup on upgrade.
- Local journals, CSV exports, environment files, credentials, logs, build artifacts and virtual environments are excluded by .gitignore. Do not attach private exports to public GitHub issues.

## What's new in 5.2

Select **Value aware (experimental)** under Paper strategy, then choose Start / Apply. Existing and new wallets default to the 5.1 baseline unless you explicitly select the experiment. The value-aware policy limits re-entries to two total completed purchases per market, requires a 30/60/120 second cooldown (5m/15m/1h), stronger net edge and a changed signal; its 91% profit exit compares executable net proceeds with estimated settlement value, allowing a one-cent-per-share uncertainty margin. Existing other exit rules, manual controls and hard exposure caps remain. These thresholds are unvalidated research parameters. The matched **Edge 1pp / value** shadow wallet isolates the exit comparison against the existing managed/hold policies; it uses one entry per market and does not test re-entry.

### Logging profiles and storage

| Profile | Routine decision heartbeat | Market snapshot interval (5m/15m/1h) | Depth per side |
|---|---|---|---|
| Balanced (default) | 60 sec | 30/60/120 sec | 10 levels |
| Lightweight | 120 sec | 60/120/240 sec | None |
| Research | 5 sec | 30/60/120 sec | 30 levels |

Decision changes are recorded promptly (up to a 2-second debounce in compact profiles); actual buy/sell decisions bypass debounce. The synchronous ledger and lifecycle events are not sampled. Balanced and Lightweight omit duplicate related-market feature dumps, while the trade ledger retains the entry decision. BUY history contains compact metadata rather than a second full trade-detail copy even in Research mode. Reduced depth/cadence makes replay less complete, especially Lightweight (no depth-based replay). Live evaluation cadence is unchanged.

**System health** lists journal, sidecar, backup and archive sizes. Traditional installs retain the two newest *managed* backups after a verified backup succeeds; legacy backups and manually named exports are never automatically removed. Existing databases are not automatically pruned, compacted or rewritten.

To reclaim existing disk space, close every Prediction Lab window, ensure ample free space and retain a verified backup. Use PowerShell or Command Prompt in the source or installed app directory:

```powershell
.\Storage.cmd status
.\Storage.cmd archive --days 7
.\Storage.cmd backup
.\Storage.cmd archive --days 7 --apply
.\Storage.cmd compact --apply
```

The first archive command previews eligible rows. The second requires typing ARCHIVE; it compresses and verifies old SAMPLE and DECISION records **only for officially settled markets**, then deletes those rows in one transaction. No trades, BUY/SELL events, settlement events, equity, wallet records, or calibration predictions are removed. The archive is a gzip JSON-lines file beside the journal, with table/row metadata and original JSON payloads. Keep it for forensic research; archived samples are no longer included in normal history exports, opportunity review or replay. No automatic archive restore/import is implemented. Compaction is a separate explicit operation requiring COMPACT and free disk space of at least twice the current DB size. It may take time. Do not delete the live journal or WAL/SHM files. Old pre-5.2 backups can be moved to external storage manually after verifying the newest backup.

## Features

- Live market views for BTC, ETH, SOL and XRP up/down markets.
- Paper wallet with manual and autonomous simulated entries, exits and partial closes.
- Fee-aware depth simulation, freshness checks, settlement tracking and configurable allocation.
- Dashboard, decision inspector, structured audit records, and CSV exports.
- Independent shadow wallets with experimental entry thresholds and exit strategies.
- Historical forecast calibration and post-trade sale-versus-settlement comparisons.
- Optional scale-ins and per-asset and portfolio exposure caps.
- Local SQLite history with additive schema migrations and background analytics.

## Development and tests

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -v
```

If the environment already exists, use its Python executable directly. The offline tests create isolated temporary databases. To run the synthetic processing benchmark, use `python benchmark.py`; `live_check.py` separately checks public feed connectivity using a temporary paper journal.

| Module | Responsibility |
|---|---|
| app.py | Tk desktop dashboard, controls and exports |
| engine.py | Data feeds, paper execution, SQLite ledger, settlement |
| decision.py / intelligence.py | Forecast and decision calculations |
| continuity.py | Official target-price provenance and cache |
| research.py / shadow.py / learning.py | Strategy experiments and descriptive validation |
| audit.py / performance.py / exports.py | Audit writer, analytics and safe export |
| policy.py / telemetry.py / storage.py | Experimental policy, logging profiles and offline maintenance |
| test_*.py | Offline regression and integration tests |

## Current status and known limitations

- 69 offline regression tests passed for 5.2; see TEST-RESULTS-5.2.txt. The 5.1 test report is retained.
- Native Windows GUI/installer and live-feed behavior were not verified during the 5.2 development run.
- Session 17 demonstrated active paper execution but negative realized returns. The experimental policy is not yet validated. Missing official target data and stale quotes remain possible. Missing official target data, stale quotes, missing fees, insufficient modeled edge and risk limits can block paper entries. Check the **Positions** decision column and **System health** before reporting an issue.
- Observed market depth is not exchange queue position or guaranteed fillability. Coinbase prices are a proxy rather than the official resolution oracle. Partial forecasts cannot be used for fills.
- Research strategies do not automatically promote themselves into the main policy. This is an experimental research tool, not a proven profitable trading system.

See CHANGELOG.md and the test reports for release details. See CONTRIBUTING.md for bug reports and development guidance.
