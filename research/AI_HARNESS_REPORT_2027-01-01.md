# AI verdict harness: first result (2027-01-01)

**Question.** On the recorded MNQ alerts, did Gemini's opinion (`gemini-3.1-pro-preview`) improve trading?

**Answer.** Not shown, in either direction.
- Its **refusals** did not pick out worse trades than entering at a neighbouring minute.
- Its **approvals** did well, but there are only 7 of them, and the result disappears with other exits.

Method: [`ai_harness/README.md`](ai_harness/README.md), committed before the first run (`cf465356`).

## Sample

213 directional MNQ alerts with a first-revision verdict (2026-03-25 to 04-10): 204 refused, 9 approved.
51 were excluded because the market was closed or closing; 45 of those fall on Good Friday and the
weekend after it. **162 remain over 8 sessions: 155 refused, 7 approved (all SHORT).**

## Result with the reference rules

Net of $2 per round trip, 1 contract:

| Group | Trades | Win rate | PF | $/trade | Total | Max drawdown | $/trade at $10 cost |
|---|---|---|---|---|---|---|---|
| Without AI (every alert) | 162 | 39.5% | 0.97 | -1.99 | -$322 | $2,329 | -9.99 |
| With AI (approved only) | 7 | 57.1% | 3.18 | +78.04 | +$546 | $182 | +70.04 |
| Refused | 155 | 38.7% | 0.91 | -5.60 | -$868 | $2,759 | -13.60 |
| Refused, SHORT only | 87 | 41.4% | 1.11 | +6.54 | +$569 | $1,936 | -1.46 |

**Refusals.** Refused alerts did $1.00 per trade *better* than neighbouring entries, 95% interval
[-$7.52, +$15.50]. The pre-set rule needed the whole interval below zero. Refusing avoided losses only
in the sense that not trading avoids fees and noise.

**Approvals.** Picking as many SHORT alerts at random on the same days does as well in 3.0% of draws.
That is not proof, for three reasons:
- 7 trades, against a pre-set minimum of 30;
- removing either of two trades moves p from 0.03 to above 0.09, and the two best trades make $446 of the $546;
- it depends on the exits, as the variants show.

## Variants (reported, not used to choose)

| Variant | Approved $/trade | p (random pick) | Refused minus neighbours, 95% |
|---|---|---|---|
| Reference | +78.04 | 0.030 | +1.00 [-7.52, +15.50] |
| Entry at alert time | +78.04 | 0.031 | +3.70 [-5.08, +18.62] |
| Stop 2 / target 3 x ATR | **-8.02** | 0.194 | -11.51 [-30.38, +17.04] |
| ATR on 1h bars | +30.23 | 0.376 | -5.72 [-29.56, +18.21] |

## Checks

- A second implementation, sharing no code with the harness (`core.py` not imported, ATR buckets built in
  SQL), gives the same counts, win rates, averages and totals for the reference rules.
- 27 unit tests: fills, gaps, both-touched bars, daylight saving, 17:00 ET boundary, weekend, no look-ahead
  in the ATR.

## What a real test needs

Dollar results vary by about $140 per trade. Detecting a $20 per trade advantage takes about 302
approved trades (80% power); $40 takes about 76. This model approved 7 alerts in 8 sessions.

So replaying this sample again with other settings or models cannot settle the question. The useful next
step is forward: record verdicts on new alerts, before the outcome exists, and grade them with this harness.

## Side findings

- `simulation_status` on these reviews is wrong (13 LOSS, 0 WIN recorded). Do not use it.
- Alerts kept firing, and the AI kept being called, while the market was closed.
- `MentorMemoryService.findSimilar` has no date filter: any replay with memory on would see the future.
