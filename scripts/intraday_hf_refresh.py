#!/usr/bin/env python3
"""Refresh the public HF intraday snapshot (H-BRK-1 public-only confirmation).

Downloads the latest Radha7 stockwise minute files for U-300T ever-members
plus the xxparthparekhxx metadata (adjustments.csv, calendar.csv,
symbols.csv), verifies SHA-256 against the committed manifest
(config/intraday/hf_snapshot_manifest.json), diffs adjustments.csv against
the previous snapshot, re-runs the §4.3 Bhavcopy reconciliation on sessions
newer than the local store, and appends only gated sessions.

No credentials anywhere: both datasets are public. The forward window
(sessions after 2026-11-14, the registration snapshot) accumulates through
this script and is evaluated once when >= 60 sessions exist.

Usage:
    python3 scripts/intraday_hf_refresh.py --dry-run
    python3 scripts/intraday_hf_refresh.py            # refresh + gate + append
    python3 scripts/intraday_hf_refresh.py --write-manifest
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import requests

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

DATA = REPO / "data" / "intraday"
MANIFEST = REPO / "config" / "intraday" / "hf_snapshot_manifest.json"
STAGING = DATA / "refresh_staging"
HDR = {"User-Agent": "Mozilla/5.0"}
STOCKWISE = "Radha7/indian-stock-market-minute-data-stockwise"
META_REPO = "xxparthparekhxx/indian-stock-market-minute-data"


def sha256(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def hf_files(repo: str) -> list[str]:
    r = requests.get(f"https://huggingface.co/api/datasets/{repo}?blobs=true",
                     headers=HDR, timeout=120)
    r.raise_for_status()
    return [s["rfilename"] for s in r.json()["siblings"]]


def hf_download(repo: str, path: str) -> bytes:
    from urllib.parse import quote
    url = f"https://huggingface.co/datasets/{repo}/resolve/main/{quote(path)}"
    r = requests.get(url, headers=HDR, timeout=300)
    r.raise_for_status()
    return r.content


def plan(ever: list[str]) -> dict:
    files = [f for f in hf_files(STOCKWISE) if f.endswith("minute.parquet")]
    by_symbol = {}
    for f in files:
        by_symbol.setdefault(f.split("/")[-2], f)
    for sym in list(by_symbol):
        if "_" in sym:
            by_symbol.setdefault(sym.replace("_", "&"), by_symbol[sym])
    for sym, alias in {"MAHINDCIE": "CIEINDIA", "SWANENERGY": "SWANCORP",
                       "DHANISERVICES": "DHANI", "TATAMETALI": "TATAMETAL"}.items():
        if alias in by_symbol:
            by_symbol[sym] = by_symbol[alias]
    todo = {s: by_symbol[s] for s in ever if s in by_symbol}
    return {"minute_files": todo,
            "missing": [s for s in ever if s not in todo]}


def diff_adjustments(old: Path, new_blob: bytes) -> list[str]:
    new = pl.read_csv(io.BytesIO(new_blob))
    if not old.exists():
        return [f"adjustments.csv: first snapshot ({new.height} rows)"]
    prev = pl.read_csv(old)
    j = new.join(prev, on="symbol", how="full", suffix="_prev")
    out = []
    for r in j.iter_rows(named=True):
        if r["factor_prev"] is None:
            out.append(f"new adjusted symbol {r['symbol']}: factor {r['factor']}")
        elif r["factor"] is None:
            out.append(f"removed adjusted symbol {r['symbol']}")
        elif abs(r["factor"] / r["factor_prev"] - 1) > 1e-9:
            out.append(f"{r['symbol']}: factor {r['factor_prev']} -> {r['factor']}"
                       " (new split/bonus replacement)")
    return out or ["adjustments.csv unchanged"]


def gate_new_sessions(symbols: list[str], new_sessions: list[date]) -> dict:
    """§4.3-style reconciliation restricted to the new sessions."""
    from algotrade.intraday.data import derive_applied_factors

    rows = []
    for d in new_sessions:
        url = ("https://archives.nseindia.com/products/content/"
               f"sec_bhavdata_full_{d.strftime('%d%m%Y')}.csv")
        r = requests.get(url, headers=HDR, timeout=120)
        if r.status_code != 200:
            continue
        b = pl.read_csv(io.BytesIO(r.content))
        rows.append(b.with_columns(pl.lit(d).alias("session")))
    if not rows:
        return {"pass": False, "reason": "no Bhavcopy for new sessions"}
    bhav = pl.concat(rows, how="diagonal").with_columns(
        pl.col("SYMBOL").str.strip_chars().alias("symbol"),
        pl.col("OPEN_PRICE").cast(pl.Float64).alias("bo"),
        pl.col("HIGH_PRICE").cast(pl.Float64).alias("bh"),
        pl.col("LOW_PRICE").cast(pl.Float64).alias("bl"),
        pl.col("TTL_TRD_QNTY").cast(pl.Float64).alias("bv"))
    checks = []
    for sym in symbols:
        p = STAGING / "minute" / f"{sym}.parquet"
        if not p.exists():
            continue
        m = pl.read_parquet(p).with_columns(
            pl.col("timestamp_utc").dt.convert_time_zone("Asia/Kolkata")
            .dt.replace_time_zone(None).alias("ts"))
        daily = (m.sort("ts").group_by(pl.col("ts").dt.date().alias("session"))
                 .agg(pl.col("open").first().alias("o"),
                      pl.col("high").max().alias("h"),
                      pl.col("low").min().alias("l"),
                      pl.col("volume").sum().alias("v"))
                 .with_columns(pl.lit(sym).alias("symbol")))
        j = daily.join(bhav.filter(pl.col("symbol") == sym)
                       .select(["session", "bo", "bh", "bl", "bv"]),
                       on="session", how="inner")
        if j.is_empty():
            continue
        pairs = j.select("symbol", "session", "bo", "o")
        exd, totals, divs = derive_applied_factors(pairs)
        f = float(totals["factor_total"][0]) if totals.height else 1.0
        # F(t) per session from multiplicative steps; D(t) from divsteps
        f_of = {}
        cum = 1.0
        steps = sorted(exd.iter_rows(named=True), key=lambda r: r["ex_date"])
        d_of = {}
        dsteps = sorted(divs.iter_rows(named=True), key=lambda r: r["start_date"])
        for r in j.sort("session").iter_rows(named=True):
            while steps and steps[0]["ex_date"] <= r["session"]:
                cum *= steps.pop(0)["factor"]
            f_of[r["session"]] = f / cum
            d = 0.0
            for ds in dsteps:
                if ds["start_date"] <= r["session"]:
                    d = ds["d_level"]
            d_of[r["session"]] = d
        j = j.with_columns(
            pl.col("session").replace_strict(f_of, default=f).alias("_f"),
            pl.col("session").replace_strict(d_of, default=0.0).alias("_d"))
        j = j.with_columns(
            (((pl.col("o") + pl.col("_d")) * pl.col("_f") - pl.col("bo")).abs()
             <= 0.005).alias("open_ok"),
            (((pl.col("h") + pl.col("_d")) * pl.col("_f") - pl.col("bh")).abs()
             <= 0.51).alias("h_ok"),
            (((pl.col("l") + pl.col("_d")) * pl.col("_f") - pl.col("bl")).abs()
             <= 0.51).alias("l_ok"),
            (pl.col("v") / pl.col("bv")).alias("vr"))
        checks.append(j)
    if not checks:
        return {"pass": False, "reason": "no overlapping symbol-sessions"}
    allj = pl.concat(checks)
    open_pct = float(allj["open_ok"].mean())
    hl_pct = float((allj["h_ok"] & allj["l_ok"]).mean())
    vol_med = float(allj["vr"].median())
    ok = open_pct >= 0.99 and hl_pct >= 0.99 and 0.90 <= vol_med <= 1.001
    return {"pass": ok, "symbol_sessions": allj.height,
            "open_exact": open_pct, "hl_within_tick": hl_pct,
            "volume_median_ratio": vol_med}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--write-manifest", action="store_true")
    args = ap.parse_args()

    ever = json.loads((DATA / "ever_members.json").read_text())["symbols"]
    p = plan(ever)
    print(f"ever-members: {len(ever)}; downloadable: {len(p['minute_files'])}; "
          f"missing upstream: {p['missing']}")
    if args.dry_run:
        print("plan: download minute files + metadata to staging, verify "
              "SHA-256 vs manifest, diff adjustments.csv, gate new sessions "
              "vs Bhavcopy, append gated sessions to data/intraday/minute/")
        return 0

    (STAGING / "minute").mkdir(parents=True, exist_ok=True)
    manifest = {}
    if MANIFEST.exists() and not args.write_manifest:
        manifest = json.loads(MANIFEST.read_text())
    new_manifest = {}
    for sym, path in sorted(p["minute_files"].items()):
        blob = hf_download(STOCKWISE, path)
        digest = sha256(blob)
        new_manifest[path] = digest
        if manifest and manifest.get(path) not in (None, digest):
            print(f"hash changed (snapshot refreshed): {path}")
        (STAGING / "minute" / f"{sym}.parquet").write_bytes(blob)
    for name in ("adjustments.csv", "calendar.csv", "symbols.csv"):
        blob = hf_download(META_REPO, name)
        new_manifest[name] = sha256(blob)
        if name == "adjustments.csv":
            for line in diff_adjustments(DATA / "adjustments.csv", blob):
                print(line)
        (STAGING / name).write_bytes(blob)
    if args.write_manifest or not MANIFEST.exists():
        MANIFEST.parent.mkdir(parents=True, exist_ok=True)
        MANIFEST.write_text(json.dumps(new_manifest, indent=1, sort_keys=True))
        print(f"manifest written: {MANIFEST} ({len(new_manifest)} files)")

    # sessions newer than the local store
    local_max = date(2022, 1, 1)
    sample = next(iter(p["minute_files"]), None)
    if sample and (DATA / "minute" / f"{sample}.parquet").exists():
        m = pl.read_parquet(DATA / "minute" / f"{sample}.parquet")
        local_max = m["timestamp_utc"].dt.date().max()
    staged = pl.read_parquet(STAGING / "minute" / f"{sample}.parquet")
    staged_max = staged["timestamp_utc"].dt.date().max()
    new_sessions = [local_max + timedelta(days=i)
                    for i in range(1, (staged_max - local_max).days + 1)]
    new_sessions = [d for d in new_sessions if d.weekday() < 5]
    print(f"local store to {local_max}; snapshot to {staged_max}; "
          f"{len(new_sessions)} candidate new sessions")
    if not new_sessions:
        print("nothing new to gate/append")
        return 0
    verdict = gate_new_sessions(sorted(p["minute_files"]), new_sessions)
    print("new-session gate:", verdict)
    if not verdict["pass"]:
        print("GATE FAIL: staging kept, local store untouched")
        return 2
    appended = 0
    for sym in p["minute_files"]:
        staged_df = pl.read_parquet(STAGING / "minute" / f"{sym}.parquet")
        local_p = DATA / "minute" / f"{sym}.parquet"
        if local_p.exists():
            local_df = pl.read_parquet(local_p)
            merged = pl.concat([local_df, staged_df]).unique(
                subset=["timestamp_utc"], keep="last").sort("timestamp_utc")
        else:
            merged = staged_df
        merged.write_parquet(local_p)
        appended += 1
    for name in ("adjustments.csv", "calendar.csv", "symbols.csv"):
        (DATA / name).write_bytes((STAGING / name).read_bytes())
    print(f"appended gated sessions for {appended} symbols")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
