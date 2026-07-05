#!/usr/bin/env python3
"""Build the back-adjusted continuous MNQ 1m research tape for the confirmation
walk-forward study (see CONFIRMATION_WALKFORWARD_REPORT_2026-07-05.md).

Sources
  - research/mnq_1m.csv     local export (H6 Jan-01->Mar-11, M6 Mar-12->Jun-10,
                            front-month correct; columns: epoch,o,h,l,c,vol,contract)
  - prod API 1m             /api/candles/MNQ/1m/range  (30d retention, entirely on
                            the CURRENT front month — U6 for June 2026)

Method
  - Constant back-adjustment to the newest-contract reference:
      s2 = median same-timestamp close diff (prod - local) on the first overlap day
      s1 = median(first 3h of new contract) - median(last 3h of old) at the local roll seam
    H6 bars shifted by s1+s2, M6 bars by s2, prod bars unshifted.
  - Corrupted days (contract flip-flops, detected as >100pt intraday jumps with
    <=2min spacing) are dropped entirely (2026-06-15 at the time of the study).
  - 10m and 1h series are re-aggregated from the SAME merged 1m tape (epoch-bucket
    floor), so Phase A (10m/1h) and Phase B (1m fills) share one consistent source.

Output: mnq_1m.json / mnq_10m.json / mnq_1h.json (bare arrays of
{time,open,high,low,close,volume}) in --out, consumed via -Dpb.data.dir=<out>.

Usage: python3 build_confirmation_tape.py --prod http://100.69.177.128:3000 \
           --csv research/mnq_1m.csv --from 2026-06-01T00:00:00Z --out /tmp/pbdata
"""
import argparse
import datetime
import json
import statistics
import urllib.request
from collections import defaultdict


def ut(t):
    return datetime.datetime.fromtimestamp(t, datetime.UTC).strftime('%Y-%m-%d %H:%M')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--prod', default='http://100.69.177.128:3000')
    ap.add_argument('--csv', default='research/mnq_1m.csv')
    ap.add_argument('--from', dest='frm', default='2026-06-01T00:00:00Z')
    ap.add_argument('--to', dest='to', default=None,
                    help='default: now')
    ap.add_argument('--out', default='/tmp/pbdata')
    args = ap.parse_args()

    import os
    os.makedirs(args.out, exist_ok=True)
    to = args.to or datetime.datetime.now(datetime.UTC).strftime('%Y-%m-%dT%H:%M:%SZ')

    # local CSV
    local = []
    with open(args.csv) as f:
        for line in f:
            p = line.strip().split(',')
            local.append([int(p[0]), float(p[1]), float(p[2]), float(p[3]),
                          float(p[4]), int(p[5]), p[6]])
    contracts = sorted({r[6] for r in local})
    print(f'local: {len(local)} bars {ut(local[0][0])} -> {ut(local[-1][0])} contracts={contracts}')

    # prod 1m
    url = (f'{args.prod}/api/candles/MNQ/1m/range?from={args.frm}&to={to}&limit=50000')
    prod = json.load(urllib.request.urlopen(url))['candles']
    prod = sorted(prod, key=lambda b: b['time'])
    print(f'prod 1m: {len(prod)} bars {ut(prod[0]["time"])} -> {ut(prod[-1]["time"])}')

    # s2: prod-vs-local basis on the first overlap day
    cut = prod[0]['time']
    loc_close = {r[0]: r[4] for r in local}
    d0 = [b['close'] - loc_close[b['time']] for b in prod
          if b['time'] in loc_close and b['time'] < cut + 86400]
    s2 = statistics.median(d0) if d0 else 0.0

    # s1: basis at the local roll seam (contract change inside the CSV)
    seam_i = next(i for i in range(1, len(local)) if local[i][6] != local[i - 1][6])
    seam_t = local[seam_i][0]
    old_win = [r[4] for r in local if seam_t - 10800 <= r[0] < seam_t]
    new_win = [r[4] for r in local if seam_t <= r[0] <= seam_t + 10800]
    s1 = statistics.median(new_win) - statistics.median(old_win)
    old_contract = local[seam_i - 1][6]
    print(f's1 ({old_contract} seam @{ut(seam_t)}) = {s1:+.2f}pt   s2 (@{ut(cut)}) = {s2:+.2f}pt')

    # detect corrupted prod days: >100pt jumps with <=2min spacing
    bad_days = set()
    for i in range(1, len(prod)):
        if (abs(prod[i]['open'] - prod[i - 1]['close']) > 100
                and prod[i]['time'] - prod[i - 1]['time'] <= 120):
            bad_days.add(datetime.datetime.fromtimestamp(
                prod[i]['time'], datetime.UTC).strftime('%Y-%m-%d'))
    if bad_days:
        print(f'DROPPING corrupted prod days (contract flip-flops): {sorted(bad_days)}')

    tape = []
    for r in local:
        if r[0] >= cut:
            continue
        shift = (s1 + s2) if r[6] == old_contract else s2
        tape.append({'time': r[0], 'open': r[1] + shift, 'high': r[2] + shift,
                     'low': r[3] + shift, 'close': r[4] + shift, 'volume': r[5]})
    for b in prod:
        d = datetime.datetime.fromtimestamp(b['time'], datetime.UTC).strftime('%Y-%m-%d')
        if d in bad_days:
            continue
        tape.append({'time': b['time'], 'open': b['open'], 'high': b['high'],
                     'low': b['low'], 'close': b['close'], 'volume': b['volume']})
    tape.sort(key=lambda b: b['time'])

    # validation
    bad = [(ut(tape[i - 1]['time']), round(abs(tape[i]['open'] - tape[i - 1]['close']), 1))
           for i in range(1, len(tape))
           if abs(tape[i]['open'] - tape[i - 1]['close']) > 100
           and tape[i]['time'] - tape[i - 1]['time'] <= 120]
    print(f'final tape: {len(tape)} bars {ut(tape[0]["time"])} -> {ut(tape[-1]["time"])}')
    print('residual intraday >100pt jumps:', bad if bad else 'NONE')
    assert not bad, 'tape still contains contract flip-flops — inspect before use'

    def agg(sec):
        out, order = {}, []
        for b in tape:
            k = b['time'] // sec * sec
            if k not in out:
                out[k] = dict(time=k, open=b['open'], high=b['high'],
                              low=b['low'], close=b['close'], volume=b['volume'])
                order.append(k)
            else:
                a = out[k]
                a['high'] = max(a['high'], b['high'])
                a['low'] = min(a['low'], b['low'])
                a['close'] = b['close']
                a['volume'] += b['volume']
        return [out[k] for k in order]

    json.dump(tape, open(f'{args.out}/mnq_1m.json', 'w'))
    json.dump(agg(600), open(f'{args.out}/mnq_10m.json', 'w'))
    json.dump(agg(3600), open(f'{args.out}/mnq_1h.json', 'w'))
    print(f'wrote mnq_1m/10m/1h.json to {args.out}')


if __name__ == '__main__':
    main()
