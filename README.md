# Prediction Lab

**A desktop prediction-market research lab for paper trading and strategy experiments.**

Prediction Lab streams public Polymarket order-book data and Coinbase spot-price proxies, estimates probabilities, simulates entries and exits against observed depth, and records decisions and outcomes in a local SQLite journal. Version **5.1** is the current research baseline.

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
| test_*.py | Offline regression and integration tests |

## Current status and known limitations

- 62 offline regression tests passed for 5.1; see TEST-RESULTS-5.1.txt.
- Native Windows GUI/installer and live-feed behavior were not verified during the 5.1 development run.
- A no-trade report in 5.1 is under investigation. Missing official target data, stale quotes, missing fees, insufficient modeled edge and risk limits can block paper entries. Check the **Positions** decision column and **System health** before reporting an issue.
- Observed market depth is not exchange queue position or guaranteed fillability. Coinbase prices are a proxy rather than the official resolution oracle. Partial forecasts cannot be used for fills.
- Research strategies do not automatically promote themselves into the main policy. This is an experimental research tool, not a proven profitable trading system.

See CHANGELOG.md and the test reports for release details. See CONTRIBUTING.md for bug reports and development guidance.
