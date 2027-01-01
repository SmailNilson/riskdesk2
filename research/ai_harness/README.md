# AI verdict harness

Answers one question: **would trading have gone better with the AI's opinion than without it?**

It takes alerts for which an AI verdict was recorded (`mentor_signal_reviews`), replays every
one of them on 1m candles with the *same* mechanical exits, and compares what the AI approved
with what it refused. Any other model can be graded on the same situations with a verdict file.

No AI call is made. Data comes only from the local PostgreSQL (IBKR-sourced), opened read-only.

## Run

```bash
python3 research/ai_harness/run.py                          # grade the recorded verdicts
python3 research/ai_harness/run.py --verdicts other.jsonl   # grade another model: {"id": 123, "take": true}
python3 research/ai_harness/run.py --json out.json          # aggregates, machine-readable
python3 -m unittest discover -s research/ai_harness         # tests
```

Python standard library only, plus the `psql` client. Connection: usual `PGHOST` / `PGDATABASE`
(defaults `localhost` / `riskdesk`).

## Method (fixed before looking at the results)

Committed before the first run. Changing a rule after seeing results makes them worthless:
add a new, separately named variant instead.

**Situations.** MNQ, direction LONG or SHORT, first revision, verdict present. Excluded and
counted: no 1m bar within 5 minutes after the verdict (market closed), entry from 16:55 ET to
the close, and snapshot price more than 30 points away from the candle (stale price).

**Trade.** Identical for approved and refused alerts:
- entry at the open of the first 1m bar starting at or after `completed_at`, when the verdict
  was actually available;
- stop 1.5 x ATR, target 2.25 x ATR (the Playbook confirmation profile), ATR(14, Wilder) on
  10m bars closed before entry;
- a bar touching both stop and target is a loss; a bar opening beyond the stop fills at its open;
- flat at 16:55 ET, or at the last price before a hole of more than 30 minutes.

**Costs.** $2 per round trip (as in earlier studies), and a $10 stress (observed: $7-16).

**Recorded outcomes are ignored.** `simulation_status` is wrong on these rows: reviews were
activated in batches days late. Everything is recomputed from candles.

**Main tests.**
1. *Approvals.* Every directional MNQ approval is a SHORT, so approvals are compared with refused
   SHORTs only. Reference: pick the same number of SHORT alerts at random on the same days
   (20,000 draws). Without this, a falling market would look like skill.
2. *Refusals.* Did refusing avoid losses? Each refused alert is compared with the average of
   entering at any other minute within 2 hours, same direction, same session. Confidence interval
   by resampling whole days, because alerts of one day are not independent.

**Reading the result.**
- "Refusals helped" requires the refused alerts to do worse than those neighbouring entries, with the whole
  95% interval below zero. Losing money is not enough: any entry pays the fees.
- "Approvals helped" requires p < 0.05 **and** at least 30 approved trades. This sample has at
  most 11, so the approval side **cannot** be proven here, whatever the numbers say.

**Variants**, reported and never used to choose: entry at alert time, stop 2 / target 3 x ATR,
ATR on 1h bars, one position at a time.

**Known before the run.** The approved plans had already been replayed by hand with the AI's own
entry/stop/target (2 wins, 6 losses, 4 never filled). The harness uses different, common exits.

## Limits

- 14 days, one market, one model (`gemini-3.1-pro-preview`): enough to reject an idea, not to prove one.
- A model trained after April 2026 may already know these prices. Grade newer models forward only.
- `MentorMemoryService.findSimilar` has no date filter. Replaying the past with memory on would
  show the model memories from after the trade.
