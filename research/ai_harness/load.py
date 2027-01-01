"""Read-only access to the local PostgreSQL through psql."""
import json
import os
import shutil
import subprocess

from core import Bar

INSTRUMENT = "MNQ"

SITUATIONS = f"""
select json_build_object(
  'id', id, 'side', action, 'timeframe', timeframe, 'category', category, 'verdict', verdict,
  'alert_ts', extract(epoch from created_at), 'verdict_ts', extract(epoch from completed_at),
  'snapshot_price', (snapshot_json::json->'metadata'->>'current_price')::numeric)
from mentor_signal_reviews
where instrument = '{INSTRUMENT}' and action in ('LONG', 'SHORT') and revision = 1
  and verdict is not null and completed_at is not null
order by completed_at, id"""

CANDLES = """
select json_build_array(extract(epoch from timestamp)::bigint, open, high, low, close)
from candles
where instrument = '{instrument}' and timeframe = '1m'
  and timestamp >= to_timestamp({start}) and timestamp < to_timestamp({end})
order by timestamp"""


def query(sql):
    psql = shutil.which("psql") or "/opt/homebrew/bin/psql"
    env = {"PGHOST": "localhost", "PGDATABASE": "riskdesk", **os.environ,
           "PGOPTIONS": "-c default_transaction_read_only=on"}
    done = subprocess.run([psql, "-X", "-w", "-At", "-v", "ON_ERROR_STOP=1", "-c", sql],
                          env=env, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"PostgreSQL: {done.stderr.strip()}")
    return [json.loads(line) for line in done.stdout.splitlines()]


def situations():
    return query(SITUATIONS)


def candles(start, end):
    return [Bar(int(r[0]), *map(float, r[1:]))
            for r in query(CANDLES.format(instrument=INSTRUMENT, start=int(start), end=int(end)))]
