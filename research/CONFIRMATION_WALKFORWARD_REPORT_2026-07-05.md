# MNQ 10m Confirmation — Walk-Forward & Robustness Study (Track B)

**Date:** 2026-07-05 · **Window:** 2026-01-01 → 2026-07-03 · **Harness:** `PlaybookBacktestHarnessTest#runConfirmationWalkForwardStudy` (+ `#runLiveWindowReconciliation`)
**Adversarially verified** by 3 independent audits (code/look-ahead, data integrity, statistics). Every headline number was reproduced bit-identical by an independent Python re-implementation.

## Why this study

The shipped `MNQ_10M_CONFIRMATION` profile was validated **full-window only** (#450). Live paper (Jun-16 → Jul-01) showed decay, a bleeding LONG leg (0W/7L since Jun-19), and toxic late-session entries — prompting three candidate fixes: kill the LONG leg, add a 14:30 ET entry cutoff, gate on `MarketRegimeDetector`. **This study tested all three before shipping any. All three failed validation.** It also re-derived what the honest evidence for the strategy actually is.

## Data build (back-adjusted continuous research tape)

- Sources: `research/mnq_1m.csv` (local export: H6 Jan-01→Mar-11, M6 Mar-12→Jun-10, front-month-correct) + prod `/api/candles/MNQ/1m/range` Jun-01→Jul-03 (**entirely U6** — prod re-backfilled June on the September contract).
- Constant shifts to U6 reference: H6 **+452.25 pt** (s1 +160.50 M6−H6 @Mar-12 seam + s2), M6 **+291.75 pt** (s2 = U6−M6 median same-timestamp diff, 10,877 overlap bars). Audit verified the shifts are exactly constant on all bars and that the ALIGN/NOCOUNTER regime gates are **provably shift-invariant** (EMA ordering + absolute BB width).
- **2026-06-15 dropped entirely**: prod tape that day interleaves M6 bars inside U6 (six ±300 pt intraday flip-flops). Audit: zero sims spanned the hole; exclusion slightly *flatters* the pre-live SHORT stretch (Jun-15 was the one rebound day).
- Validation: 177,225 bars, strictly monotonic, 0 duplicates, 0 OHLC violations, 0 residual >100 pt intraday jumps; Mar-12 seam residual ≈ +0.5–7 pt; 10m/1h files are bit-exact re-aggregations of the same 1m tape. Rebuild: `research/build_confirmation_tape.py`.
- ⚠️ **Prod June/July 1m volume is corrupted** (found by the data audit): June mean 1m volume 54,186 vs 1,273–1,554 all other months; single bars up to **14.4M contracts** (Jun-24 20:44), 12% flat o=h=l=c placeholder bars in June, 14% zero-volume RTH bars in July. Prices are fine; volume-fed checklist gates (POC/VAH/VAL, delta) are less trustworthy in June/July decisions. Needs a prod re-backfill (separate task).

## Phase A parity vs #450 (window ≤ Jun-10)

| Leg | This study | #450 reference | Verdict |
|---|---|---|---|
| LONG RTH | +$4,986 · PF 1.27 · n=290 | +$5k · PF 1.30 · n=296 | ✅ parity (Δ<1.4%) |
| SHORT NO_ON | +$9,636 · PF 1.41 · n=327 | +$9.5k · PF 1.46 · n=315 | ✅ parity |

The production pipeline replay (IndicatorService → PlaybookEvaluator, 15,589 decisions in 396 s) and the rebuilt tape are sound.

## Full-window results (Jan → Jul-03, $2/RT, K=1)

| Variant | net | PF | WR | maxDD | monthly |
|---|---|---|---|---|---|
| **LONG baseline** | **+$4,854** | 1.25 | 44.2% | $1,725 | +151 / −510 / +817 / **+2950** / +1125 / +1050 / −72 |
| LONG cut=14:30 | +$441 | 1.05 | 41.2% | $1,856 | topDay **93%** — the surviving PnL is literally one day |
| LONG reg=ALIGN | **−$1,561** | 0.79 | 36.4% | $2,114 | kills the leg |
| **SHORT baseline** | **+$10,586** | 1.40 | 47.0% | $1,313 | −194 / +1970 / **+4181** / −142 / −177 / **+4576** / +1115 |
| SHORT cut=14:30 | +$7,430 | 1.36 | — | $1,832 | −30% |
| SHORT reg=ALIGN | +$3,198 | 1.52 | — | $1,213 | PF diff vs baseline NOT significant (t=0.44), −70% profit |
| NOCOUNTER (both) | ≈ baseline | — | — | — | near-no-op: only 1.4% of decisions are counter-regime |
| **COMBINED shipped** | **+$15,696** | 1.34 | 45.8% | $1,728 | 6/7 positive (honest: **5/6 full months**; Jul = 3-day stub) |

## Hypothesis verdicts

- **H1 — LONG leg dead?** Not *proven* dead: full-window +$4,854, positive Mar/Apr/May/early-Jun. The live 0W/7L stretch is reproducible in sim (see reconciliation) and unremarkable (P≈57% of at least one such 30-trade stretch across the history). **BUT** the statistics audit shows LONG has **no significant edge even in-sample** (t=1.76, p≈0.08, on its own selection window; April alone = 54% of leg gross; ex-best-2-months ≈ $194/month ≈ zero). Corrected statement: *LONG is unproven, not proven-dead. SHORT carries all the demonstrated edge (t=2.98, p≈0.003).*
- **H2 — 14:30 ET cutoff?** **REJECTED.** Destroys both legs full-window. The June forward "19h UTC toxic" signal was window noise — shipping this would have been a textbook June-overfit.
- **H3 — production regime gate?** **REJECTED.** ALIGN kills LONG outright and is statistically indistinguishable on SHORT while sacrificing 78% of trades; NOCOUNTER barely binds. Consistent with the MarketObservation gate-ablation finding: gates concentrate, then slaughter n.

## Anchored walk-forward (test months Mar→Jul)

OOS totals — trained selection vs always-baseline: LONG +$3,931 vs **+$5,439**; SHORT +$5,210 vs **+$8,778**.
**Corrected framing (audit):** the selection chose the baseline itself in 7/10 leg-months; the whole gap comes from 3 small-train ALIGN picks. This proves (a) the *selection procedure* on small samples is harmful and (b) ALIGN is bad — it does **not** independently prove the baseline "robust". The baseline was never OOS-tested against a real alternative; its only genuine OOS evidence is Jun-11→Jul-03.

## Live-window reconciliation (the key sanity check)

| Window | Backtest | Live paper (dashboard) |
|---|---|---|
| Jun-01→15 (pre-live) | LONG +$1,550 · SHORT **+$4,315** (PF 2.21) | — (profile armed Jun-16) |
| Jun-16→Jul-03 | LONG **−$921** (30% WR) · SHORT +$1,200 | LONG −$879 (20% WR) · SHORT +$1,413 |

The harness reproduces the live window almost exactly (down to individual trades, e.g. the 30598.75/+237$ late-skip). **June's backtest profit was front-loaded into Jun-01→15's sell-off; the live stretch was genuinely mediocre — real, not a data artifact, and not evidence of strategy death.**

## What the adversarial audit changed (corrected conclusions)

1. **Winner's curse (critical):** ~85% of the +$15.7k headline ($13.4k) sits inside the #450 grid-selection window (≤Jun-10, ~576 configs). The genuinely post-selection OOS is **+$2,308 over ~83 trades (t≈1.5, p≈0.13 — not significant)**. The full-window number is consistency evidence, not OOS-validated edge.
2. **Friction (critical):** the study models $2/RT; the live theo→realistic gap is **$7–16/trade**. At realistic friction the headline drops to +$4–10k and **LONG expectancy goes to ≈0 or negative even in-sample**. Break-even friction ≈ $24.5/trade.
3. **Concentration:** Mar+Jun = 62% of combined gross. Best-2-months-removed: combined ≈ +$5.5k (survives weakly), LONG ≈ zero.
4. **Risk numbers:** realized maxDD $1,728 is a **21st-percentile** draw (MC: median $2,151, p95 $3,612); expect ~11-loss streaks; prudent sizing ≈ **$9k/contract**.
5. **Population mismatch (minor):** the backtest trades the entries live skips as LATE (33% of fills, +$4.3k gross); emulating the skip: net +$14.9k — conclusions unchanged, but live trade count will be lower pro-rata.

## Verdict

- **Ne rien changer au code de stratégie.** Every tested "improvement" (cutoff, regime gates — and by extension killing LONG on 3 weeks of forward) fails validation. The do-not-ship conclusion is airtight.
- **Ne pas armer l'auto-IBKR sur cette base.** The demonstrated, friction-robust, statistically significant edge is **SHORT-only, in-sample**; true OOS evidence is thin (+$2.3k, n.s.) and live-realistic ≈ breakeven.
- **The strategy earns its OOS evidence in paper, not by re-tuning.** Pre-registered arming criteria (set BEFORE looking at new results):
  - ≥ 60 resolved paper trades post-2026-07-05 (≈ 5–6 weeks),
  - realistic PF ≥ 1.25 on that fresh window,
  - SHORT leg realistic PF ≥ 1.15 standalone,
  - LONG leg: keep paper-tracking; arm live **SHORT-only** first if LONG stays < breakeven realistic.
- Fix the prod June/July volume corruption (separate task) — it feeds live checklist gates today.

## Artifacts

- Harness: `src/test/java/com/riskdesk/backtest/PlaybookBacktestHarnessTest.java` (Track B section; Phase A now captures the production `MarketRegimeDetector` per decision)
- Tape builder: `research/build_confirmation_tape.py` (data files are NOT committed; rebuild from prod API + local CSV)
- Run: `mvn -q -Dtest=PlaybookBacktestHarnessTest#runConfirmationWalkForwardStudy -Dpb.data.dir=<dir> test`
- Full variant results: `<dir>/pb_wf_results.json`; decision cache `<dir>/pb_wf_decisions.json`
