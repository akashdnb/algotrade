#!/usr/bin/env python
"""Confirmatory data pull: Upstox historical 1-minute candles for U-300T.

Prepared for H-BRK-1 (spec §4.2/§6, amended 2026-12-11: free Upstox-only
confirmation, no Kite subscription). NOT run during the pilot phase; no
credentials exist yet.

Behaviour
---------
* Snapshots the Upstox instrument master first (NSE equity instruments),
  saved verbatim with a SHA-256, so the pull's symbol universe is auditable.
* Pulls 1-minute candles per symbol in monthly chunks from the Upstox v3
  historical-candle endpoint (Upstox serves intraday history from Jan 2022;
  requests are capped at one month per call for minute data).
* Rate-limit pacing: at most 1,900 requests per rolling 30 minutes
  (Upstox cap is 2,000/30min), enforced by a token bucket.
* Writes one parquet per symbol-month plus a manifest.jsonl with row counts
  and SHA-256 per file. Resumable: symbol-months already in the manifest
  with a matching on-disk hash are skipped.
* The access token is read from --token-file or the UPSTOX_ACCESS_TOKEN
  environment variable. It is never hardcoded, printed, or logged.

Usage
-----
    python scripts/intraday_upstox_pull.py --dry-run
    python scripts/intraday_upstox_pull.py --token-file ~/.upstox_token \
        --symbols-file data/intraday/u300t_ever_members.json \
        --start 2022-01-01 --end 2026-11-30 \
        --out data/intraday/upstox_1m

After the pull: run the §4.3 Bhavcopy gate on this data, then the agreement
check against the HF pilot snapshot on the overlap window, then evaluate the
2025-2026 holdout ONCE (spec §6). Note the stated limitation: the HF pilot
data is itself Upstox-sourced, so agreement validates compilation integrity,
not second-vendor independence.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import sys
import time
from collections import deque
from datetime import date, timedelta
from pathlib import Path

import requests

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
CANDLE_URL = "https://api.upstox.com/v3/historical-candle/{key}/minutes/1/{to_date}/{from_date}"
RATE_LIMIT = 1900          # requests per window (Upstox cap: 2000)
RATE_WINDOW_S = 30 * 60    # 30 minutes


class RateLimiter:
    """Rolling-window limiter: at most RATE_LIMIT requests per RATE_WINDOW_S."""

    def __init__(self, limit: int = RATE_LIMIT, window_s: int = RATE_WINDOW_S):
        self.limit = limit
        self.window_s = window_s
        self.stamps: deque[float] = deque()

    def wait(self) -> None:
        now = time.monotonic()
        while self.stamps and now - self.stamps[0] >= self.window_s:
            self.stamps.popleft()
        if len(self.stamps) >= self.limit:
            sleep_for = self.window_s - (now - self.stamps[0]) + 0.5
            print(f"rate limit: sleeping {sleep_for:.0f}s", flush=True)
            time.sleep(sleep_for)
            return self.wait()
        self.stamps.append(time.monotonic())


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def month_chunks(start: date, end: date) -> list[tuple[date, date]]:
    """Split [start, end] into calendar-month chunks (Upstox 1m cap)."""
    chunks = []
    cur = start.replace(day=1)
    while cur <= end:
        nxt = (cur + timedelta(days=32)).replace(day=1)
        chunks.append((max(cur, start), min(nxt - timedelta(days=1), end)))
        cur = nxt
    return chunks


def load_token(args: argparse.Namespace) -> str:
    if args.token_file:
        token = Path(args.token_file).expanduser().read_text().strip()
    else:
        token = os.environ.get("UPSTOX_ACCESS_TOKEN", "").strip()
    if not token:
        raise SystemExit("no access token: pass --token-file or set UPSTOX_ACCESS_TOKEN")
    return token


def snapshot_instruments(out: Path, session: requests.Session) -> dict[str, str]:
    """Download the NSE instrument master; return {trading_symbol: instrument_key}."""
    resp = session.get(INSTRUMENTS_URL, timeout=60)
    resp.raise_for_status()
    raw = resp.content
    (out / "instruments_NSE.json.gz").write_bytes(raw)
    instruments = json.loads(gzip.decompress(raw))
    mapping: dict[str, str] = {}
    for inst in instruments:
        if inst.get("segment") == "NSE_EQ" and inst.get("instrument_type") == "EQ":
            mapping[inst["trading_symbol"]] = inst["instrument_key"]
    meta = {"sha256": sha256_bytes(raw), "n_instruments": len(instruments),
            "n_eq": len(mapping)}
    (out / "instruments_meta.json").write_text(json.dumps(meta, indent=1))
    print(f"instrument master: {meta['n_eq']} EQ symbols, sha256 {meta['sha256'][:12]}...")
    return mapping


def load_manifest(path: Path) -> dict[str, dict]:
    done: dict[str, dict] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                rec = json.loads(line)
                done[f"{rec['symbol']}|{rec['from']}|{rec['to']}"] = rec
    return done


def pull_chunk(session: requests.Session, limiter: RateLimiter, key: str,
               frm: date, to: date) -> list[list]:
    url = CANDLE_URL.format(key=requests.utils.quote(key, safe=""),
                            to_date=to.isoformat(), from_date=frm.isoformat())
    for attempt in range(4):
        limiter.wait()
        resp = session.get(url, timeout=60)
        if resp.status_code == 429:
            time.sleep(30 * (attempt + 1))
            continue
        resp.raise_for_status()
        payload = resp.json()
        return payload.get("data", {}).get("candles", [])
    raise RuntimeError(f"rate-limited repeatedly for {key} {frm}..{to}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--symbols-file", default="data/intraday/u300t_ever_members.json",
                    help="JSON with a 'symbols' list (U-300T ever-members)")
    ap.add_argument("--start", default="2022-01-01")
    ap.add_argument("--end", default="2026-11-30")
    ap.add_argument("--out", default="data/intraday/upstox_1m")
    ap.add_argument("--token-file", default=None)
    ap.add_argument("--dry-run", action="store_true",
                    help="print the request plan and exit; no network calls")
    args = ap.parse_args()

    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    symbols = json.loads(Path(args.symbols_file).read_text())["symbols"]
    chunks = month_chunks(start, end)
    total = len(symbols) * len(chunks)

    if args.dry_run:
        print(f"plan: {len(symbols)} symbols x {len(chunks)} monthly chunks = {total} requests")
        print(f"pacing: <={RATE_LIMIT} req / {RATE_WINDOW_S // 60} min "
              f"-> minimum wall time ~{total / RATE_LIMIT * 30:.0f} min")
        print(f"range: {start} .. {end}; out: {args.out}")
        print("first chunks:", [(str(a), str(b)) for a, b in chunks[:3]])
        return 0

    import polars as pl  # local import so --dry-run needs no data stack

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    token = load_token(args)
    session = requests.Session()
    session.headers.update({"Authorization": f"Bearer {token}",
                            "Accept": "application/json"})
    mapping = snapshot_instruments(out, session)
    missing = [s for s in symbols if s not in mapping]
    if missing:
        print(f"WARNING: {len(missing)} symbols absent from instrument master "
              f"(delisted/renamed): {missing[:20]}")

    manifest_path = out / "manifest.jsonl"
    done = load_manifest(manifest_path)
    limiter = RateLimiter()
    fetched = skipped = 0
    with manifest_path.open("a") as mf:
        for symbol in symbols:
            key = mapping.get(symbol)
            if key is None:
                continue
            for frm, to in chunks:
                tag = f"{symbol}|{frm}|{to}"
                fname = out / f"{symbol}_{frm:%Y%m}.parquet"
                if tag in done and fname.exists() and \
                        sha256_bytes(fname.read_bytes()) == done[tag]["sha256"]:
                    skipped += 1
                    continue
                candles = pull_chunk(session, limiter, key, frm, to)
                if candles:
                    df = pl.DataFrame(
                        {"ts": [c[0] for c in candles],
                         "open": [c[1] for c in candles], "high": [c[2] for c in candles],
                         "low": [c[3] for c in candles], "close": [c[4] for c in candles],
                         "volume": [c[5] for c in candles], "oi": [c[6] for c in candles]}
                    ).with_columns(pl.col("ts").str.to_datetime(time_zone="Asia/Kolkata"))
                    buf = io.BytesIO()
                    df.write_parquet(buf)
                    data = buf.getvalue()
                    fname.write_bytes(data)
                    rec = {"symbol": symbol, "instrument_key": key,
                           "from": str(frm), "to": str(to), "rows": df.height,
                           "file": fname.name, "sha256": sha256_bytes(data)}
                else:
                    rec = {"symbol": symbol, "instrument_key": key,
                           "from": str(frm), "to": str(to), "rows": 0,
                           "file": None, "sha256": None}
                mf.write(json.dumps(rec) + "\n")
                mf.flush()
                fetched += 1
                if fetched % 200 == 0:
                    print(f"progress: {fetched} fetched, {skipped} skipped, "
                          f"{total} planned", flush=True)
    print(f"done: {fetched} fetched, {skipped} skipped (resumed), "
          f"{len(missing)} symbols missing from master")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
