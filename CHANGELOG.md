# 5.5 — Probability Research (experimental)

- Continuous deterministic bid-path scenarios, target-hit probabilities, conditional time to target, adverse moves, peak/low and fee-inclusive break-even estimates.
- Compact independent path observations; missing feed coverage censors windows, no tick archive.
- Chronological grouped validation with overlap embargo, Brier comparisons and diagnostic-only conditional estimates.
- Probabilities tab and offline dense/sparse inspection tool; no changes to 5.4 paper entry/exit policy or historical ledgers.

# 5.4 — Forward Intelligence (experimental)

- New paper-only forward value policy and scenario-based quote estimates; separate settlement and review-horizon continuation estimates.
- Configurable meaningful minimum and portfolio cap; single allocation tier with cash, asset, direction, exposure and fill-depth limits.
- Time-aware forward exits, no fixed ROI exit trigger for forward lots; old policies/manual positions preserved.
- Forward dashboard, structured decision evidence, manual snapshots, two matched forward research wallets, offline quote-error evaluator.
- Settlement retries prioritize unresolved positions, check market identity and expose errors; no new external target feed.
- Preserved SQLite history and existing Windows workflows. No automatic model promotion, live trading, or validated profitability.

# Changelog

## 5.3 — Adaptive Decision Engine
- Opt-in adaptive value exits, conservative ranked entry, market memory and bounded quality/profile sizing; prior policies preserved.
- Fixed normalization of risk, drawdown, execution delay and other configuration values; exposed risk controls.
- Bounded early metadata retries and per-market degraded feed/target duration diagnostics.
- Twelve diagnostic asset/duration validation profiles and an isolated matched adaptive value shadow wallet.
- Chronological snapshot replay of three policies from SQLite or history CSV, using isolated ledgers and observed settlements.
- New Adaptive and Risk tabs, refreshed theme, active-ledger cache and compact context construction.
- 78 offline tests. No native Windows, live connectivity or profitability validation.

## 5.2 — Adaptive Strategy & Performance Edition
- Opt-in value-aware re-entry and high-confidence sale rules, with the 5.1 policy available as default baseline.
- Matched value-aware shadow exit wallet; no automatic promotion.
- Balanced, Lightweight and Research logging profiles, compact trade context and duplicate BUY detail reduction.
- Storage size diagnostics, verified managed backup rotation, explicit offline compressed archival and compaction. No automatic deletion of existing history.
- 69 offline regression tests; Windows and public live feeds not verified.

## 5.1 — Adaptive Execution & Learning Edition
- Official target-price cache and per-market discovery retries; better display-only forecasting continuity.
- Feed-triggered 50–100ms evaluation cadence, background analytics and responsive exports.
- Configurable re-entry delay, optional scale-ins, and per-asset exposure limits.
- Four new independent threshold/exit shadow strategies and a decision-review dashboard.
- Additive SQLite migrations; existing paper wallet and manual controls retained.
- 62 offline regression tests passed. Live behavior and Windows UI are not yet validated for this release.
- Repository launch and fast-forward update commands added for Windows.

## 5.0.3 — Paper Allocation
- Configurable paper target allocation and minimum modeled edge; fee-qualified depth and risk ceilings.
- Original purchase cost accounting for split lots and allocation diagnostics.

## 5.0.2 — Performance
- Retained UI rendering, cached analytics, indexed active-lot queries and faster live evaluation.

## 5.0.1 — Prediction Continuity
- Separate partial/last-known display forecasts from executable prices and improve book recovery.

## 5.0 — Adaptive Intelligence
- Modular decision logic, structured audit writer, chronological validation and post-trade review.
