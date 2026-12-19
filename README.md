# Prediction Lab

**A desktop prediction-market research lab for paper trading and strategy experiments.**

Prediction Lab streams public Polymarket order-book data and Coinbase spot-price proxies, estimates probabilities, simulates entries and exits against observed depth, and records decisions and outcomes in a local SQLite journal. Version **5.5** adds price-path probabilities, fee-inclusive recovery estimates, compact observation windows, and chronological validation on top of 5.4’s forward-value paper policy. Existing wallets retain their selected policy.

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

Run.cmd creates a local virtual environment on first launch, installs the pinned dependency, and opens the application. Subsequent launches reuse that environment unless requirements change. The engine starts paused. Select a paper session, check **Health**, then select **Start / Apply** when ready.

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

## What's new in 5.5 — Probability Research

The **Probabilities** tab separates three different questions: settlement probability (existing market card), probability at a particular review time (Forward tab), and probability of observing a target at any sampled step during a review window (new tab). These are different events, not interchangeable probabilities.

- **Live scenarios:** 64 deterministic antithetic spot paths, eight checkpoints per path, using current spot/target, volatility, drift, contract quote and forecast. Shows bid gains of 3/5/10/20¢, 5¢ adverse move, conditional median time to +5¢, median low/peak bids and fee-inclusive break-even probability. The horizon is 45/90/180 seconds for 5m/15m/1h, shortened near expiration. A hypothetical new entry uses the current ask plus fee; held positions use aggregate remaining entry cost. These are heuristic, unvalidated quote scenarios, not executable full-position liquidation or guaranteed target fills. Display updates about once a second while live inputs are available; missing inputs hide the estimates.
- **Observed paths:** independently collect one window per market/side near 75%, 50%, and 25% time remaining. Sample fresh sellable bids once per second over fixed 45/90/180s windows. Record extrema, first sampled hit times, coverage and anchor features in a compact additive SQLite table. Missing coverage (over 2.5s between eligible samples, insufficient sample count, market identity change or late completion) censors the window instead of assigning a failed target. Incomplete windows lost on shutdown are not counted.
- **Historical evidence:** price and forecast-signal bands shrink to a phase baseline. Use the most recent 36,000 windows across wallets for fitting; complete markets only, grouped by identity, chronological 70/30 split with an overlap embargo and equal market weighting. Require at least 40 fit and 20 scored holdout markets; the conditional model must improve +5¢ Brier by >0.002 without worsening −5¢ Brier. The table also shows the saved spot scenario +5¢ Brier when available (same event, fixed horizon; count shown). This is a diagnostic threshold, not a statistical proof. Historical estimates only appear near matching sampling phases and with sufficient observations. Break-even and median extrema/time remain descriptive.
- **Storage:** one compact record per completed/censored observation window, at most six per market across wallets. No tick archive. Existing logging and retention remain unchanged; Research-profile snapshot exports include scenario summaries; Balanced and Lightweight avoid that repeated payload. Manual override snapshots retain the latest displayed estimates. No deletion or backfill of old history.
- **Offline inspection:** run `python path_validate.py path/to/journal.sqlite3` for dense validation; or `python path_validate.py history.csv SESSION` to count observed rises/falls from old sparse exports without labeling gaps as misses. CSV results are not imported as learned probabilities.
- **Execution:** all existing policy choices, 5.4 allocation limits, fees, ledger, fresh-book checks and manual controls remain unchanged. Probability research is read-only with respect to paper orders. No new automatic promotion or real orders. Scenario fractions, historical hit rates and return are not yet validated as profitable.

See TEST-RESULTS-5.5.txt for test results and limitations.

## What's new in 5.4 — Forward Intelligence (experimental)

Select **Forward intelligence (experimental)** in the policy dropdown. Older wallets retain their saved policy; select a fresh paper wallet for comparative testing without deleting the journal. The new strategy has not been validated as profitable. A suggested starting paper test is $10,000, 2% target, 1 pp minimum edge, 1% meaningful minimum, 30% maximum portfolio exposure, 8% maximum position risk, Balanced logging and no scale-ins.

- **Forward scenarios:** nine equal-weight normal spot scenarios map to indicative future contract bids (45/90/180-second review horizons for 5m/15m/1h, shortened near expiry). Shrink forecasts toward the current market; subtract spreads, estimated slippage and fees. This estimates prices and threshold probabilities **at the review horizon**, not first-passage hit-before-expiry odds. It is a heuristic, not a trained or calibrated price-path model. The Forward tab displays both sides, expected net bid, settlement probability, scenario range, threshold probability and budget.
- **Decision value:** compare settlement probability (dollars per contract) with the expected net bid at review. Select the most favorable modeled alternative, then require a fee-inclusive edge and fresh official target, spot and order books. Never execute using stale scenario data. This is a simple two-horizon expected-value comparison, not a fully risk-adjusted optimal policy.
- **Meaningful sizing:** forward mode intentionally overrides the legacy sizing selector. The target field is a base **equity** allocation, multiplied by one tier (1x, 1.5x, 2.5x at 4/8 pp edge thresholds) and capped at 5% equity, 8% cash/user risk, 30% portfolio, 10% per asset and 18% same direction across assets. These are experimental hard limits for automated forward entries, not a spending quota. The configurable minimum is 0.25–5% equity (default 1%); an insufficient budget or actual qualifying book depth skips the trade, rather than making tiny purchases. Forward mode does not use the legacy potential settlement ROI, minimum settlement profit, or trailing activation gates. Re-entry still requires cooldown and changed evidence; automatic scale-ins disabled. Other policies retain their previous allocation and safeguards. Explicit manual overrides remain available.
- **Exit intelligence:** a forward lot compares fully executable net sale with its best modeled continuation value using a time-dependent uncertainty margin. No fixed percentage loss or profit trigger, including during data loss. Incomplete fresh data means wait for recovery or official settlement; it is possible to lose the entire stake. Previously opened forward lots retain this exit logic after policy changes. Manual and legacy lots retain their prior exit behavior. No forecast-triggered partial exits in forward mode yet.
- **Research:** two additional isolated $1,000 one-entry-per-market research portfolios run concurrently when Forward mode is active, using a matched entry and differing only in hold versus forward-value exit. They share live observations but do not spend the primary wallet or provide exact controlled comparisons once capital headroom differs. Manual overrides now record the latest bot snapshot for later analysis. No automatic model promotion.
- **Settlement watchdog:** prioritizes expired markets with open positions (reserves slots for background history), verifies the returned market slug, reports retry errors and oldest unresolved position age. Uses the existing official metadata provider; no new price-to-beat feed, and forecast/target outages can still prevent trading.
- **Validation:** run `python forward_validate.py path/to/journal.sqlite3 SESSION` or use an exported history CSV. It compares one midpoint observation per eligible market/side to a later sampled fresh bid and a no-change benchmark. Old 5.3 exports approximate model inputs; 5.4 records the actual scenario estimates. The script is quote-error research, not an executable strategy replay or profitability test. Do not treat sides as independent observations.
- Existing SQLite schema/history, background writer, storage profiles, Windows launch/update, manual controls and older policies are preserved. New fields are recorded in existing JSON logs and settings, with no destructive migration. See TEST-RESULTS-5.4.txt for actual validation and limitations.

## What's new in 5.3 — Adaptive Decision Engine

Select **Adaptive decision (experimental)**, then **Start / Apply**. The prior 5.1 baseline and 5.2 value-aware policies remain selectable. Settings now preserve valid user values (including drawdown stop, entry delay, risk, minimum trade size/profit/ROI and trailing activation). The automated risk cap remains at most 8% of cash per purchase, 18% portfolio exposure and 8% asset exposure; explicit manual overrides remain cash/depth constrained. Legacy sizing does not use the target cash percentage; Target allocation uses it, Adaptive risk caps the legacy calculation by it.

The adaptive policy ranks confirmed candidates using a conservative blend of model and market midpoint, fee-aware edge, spread, executable near-touch depth, remaining time and asset exposure. It commits in rank order, recomputes risk/cash/depth, rechecks freshness, and uses the same fee-aware ledger. It does not guarantee fills. Market memory is reconstructed from durable lots, including past exits, purchase count, last signal/price and realized market P/L. Re-entry rules from 5.2 are retained, and speculative entries are disabled in the adaptive mode.

Full-data adaptive exits compare executable net sale proceeds with conservative estimated hold value, explicit margins and an adverse deep-loss protection. When the official target or fresh spot is absent, the adaptive mode falls back to held-bid protection, not an invented full prediction. Explicit manual controls are retained. The new matched shadow wallet tests the adaptive value exit with the existing one-entry threshold experiments.

The **Adaptive** tab displays confirmed ranks, score, conservative probability, budget, memory, feed age and 12 asset/duration forecast profiles. Profiles use one resolved forecast per market, chronological fit/holdout with an embargo, and a shared prior. Candidate weights are diagnostic, never automatically promoted. With at least 40 fit and 20 holdout samples, a profile whose current model underperforms the market Brier score by more than .005 applies a 25% sizing haircut in adaptive mode, never an increase. Other sizing quality factors are predeclared and unvalidated. The **Risk** tab exposes settings that were previously hidden. Dashboard styling and tab labels were refreshed, not replaced with a new GUI framework.

Metadata retry timing now prioritizes the beginning of a market and backs off on failures. Health tracks elapsed degraded forecast and missing official target time for current markets, preserves verified target identity and uses the existing WebSocket/REST recovery. No new or guessed official target feed is introduced. Forecast provenance and fresh-book execution gates remain independent.

### Chronological replay

The Strategies replay button compares all three paper policies against recorded snapshot probabilities, fee-aware depth, delayed entry observations, partial sales, capital and exposure caps, and recorded settlement events. Each replay uses an isolated in-memory ledger and does not change the user's database. For a previously exported history CSV:

```powershell
.\.venv\Scripts\python.exe replay53.py "path-to-history.csv" 17 10000
```

The same command accepts a SQLite journal. Arguments are session ID and starting balance. Replay skips missing/stale quotes, cannot reconstruct ticks between snapshots, does not simulate full live execution, and does not use future outcomes before settlement. It uses common Legacy adaptive sizing, no manual trades/scale-ins/speculative entries, no historical profile haircut, and simplified snapshot momentum and confirmation. Sampled equity marks can be stale; do not use replay to certify returns or maximum drawdown. Research logging is preferable for replay; Lightweight records no depth.

Performance: active-ledger reads are cached until session, revision, rollover or a one-second safety refresh; compact contexts avoid constructing redundant related-market structured decisions. New diagnostics remain on bounded telemetry. Storage maintenance described below is unchanged.

## What's new in 5.2

Select **Value aware (experimental)** under Paper strategy, then choose Start / Apply. Existing and new wallets default to the 5.1 baseline unless you explicitly select the experiment. The value-aware policy limits re-entries to two total completed purchases per market, requires a 30/60/120 second cooldown (5m/15m/1h), stronger net edge and a changed signal; its 91% profit exit compares executable net proceeds with estimated settlement value, allowing a one-cent-per-share uncertainty margin. Existing other exit rules, manual controls and hard exposure caps remain. These thresholds are unvalidated research parameters. The matched **Edge 1pp / value** shadow wallet isolates the exit comparison against the existing managed/hold policies; it uses one entry per market and does not test re-entry.

### Logging profiles and storage

| Profile | Routine decision heartbeat | Market snapshot interval (5m/15m/1h) | Depth per side |
|---|---|---|---|
| Balanced (default) | 60 sec | 30/60/120 sec | 10 levels |
| Lightweight | 120 sec | 60/120/240 sec | None |
| Research | 5 sec | 30/60/120 sec | 30 levels |

Decision changes are recorded promptly (up to a 2-second debounce in compact profiles); actual buy/sell decisions bypass debounce. The synchronous ledger and lifecycle events are not sampled. Balanced and Lightweight omit duplicate related-market feature dumps, while the trade ledger retains the entry decision. BUY history contains compact metadata rather than a second full trade-detail copy even in Research mode. Reduced depth/cadence makes replay less complete, especially Lightweight (no depth-based replay). Live evaluation cadence is unchanged.

**Health** lists journal, sidecar, backup and archive sizes. Traditional installs retain the two newest *managed* backups after a verified backup succeeds; legacy backups and manually named exports are never automatically removed. Existing databases are not automatically pruned, compacted or rewritten.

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
| policy.py / adaptive.py | Experimental decision policy, market memory, value comparison and ranking |
| telemetry.py / storage.py | Logging profiles and offline maintenance |
| replay53.py | Isolated chronological snapshot replay (SQLite or CSV) |
| test_*.py | Offline regression and integration tests |

## Current status and known limitations

- 78 offline regression tests passed for 5.3; see TEST-RESULTS-5.3.txt. Previous test reports are retained.
- Native Windows GUI/installer and live-feed behavior were not verified during the 5.3 development run.
- Session 17 demonstrated active paper execution but negative realized returns. The experimental policy is not yet validated. Missing official target data and stale quotes remain possible. Missing official target data, stale quotes, missing fees, insufficient modeled edge and risk limits can block paper entries. Check the **Positions** decision column and **Health** before reporting an issue.
- Observed market depth is not exchange queue position or guaranteed fillability. Coinbase prices are a proxy rather than the official resolution oracle. Partial forecasts cannot be used for fills.
- Research strategies do not automatically promote themselves into the main policy. This is an experimental research tool, not a proven profitable trading system.

See CHANGELOG.md and the test reports for release details. See CONTRIBUTING.md for bug reports and development guidance.
