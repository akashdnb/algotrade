#!/usr/bin/env python3
"""H-OPT-1 Phase 0 exit gate: reconcile the public 1-minute set vs NSE.

Samples 20 seeded, year-stratified sessions (Aug 2024 excluded -- the
motivating-event month, spec §2.5) and compares per-contract daily
aggregates from the curated public data against NSE F&O Bhavcopy.

Gate (spec §8; revised 2026-12-11 after the first run's artifact analysis,
recorded in the Phase 0 report -- the original all-contracts gate is still
computed and reported for transparency):

Era <= 2024 (trade-based bars):
  - liquid contracts (bhavcopy contracts >= 100): daily open/high/low
    exact (<= Rs 0.05) on >= 99%
  - volume ratio == era lot size within 2% on >= 98% of liquid contracts
    (lot inferred from the ratio, never hardcoded; the public set shows a
    51-vs-50 quantity artifact on single-contract prints, which is why the
    volume gate is evaluated on liquid contracts)
  - OI median ratio within 2% of 1.0

Era >= 2025 (snapshot-based bars -- intrabar high/low degraded, OI
flickers to zero; closes and volumes reconcile):
  - daily close median abs diff <= Rs 1.00 (last 1-min close vs NSE
    weighted close differ definitionally; observed medians 0.05-0.55)
  - volume ratio == era lot size within 1% on >= 99% of traded contracts
  - high/low and OI reported as known-degraded, not gated; research use
    of 2025+ data is restricted to close-based features (spec §8)

More than 2 failing sessions rejects the source for that era.

Usage:
    python reconcile.py --data-dir data/research/options_divergence
"""

from __future__ import annotations

import argparse
import io
import json
import random
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

SEED = 20261211
PER_YEAR = {2021: 3, 2022: 4, 2023: 4, 2024: 4, 2025: 4, 2026: 1}
NEW_FORMAT_FROM = pd.Timestamp("2024-07-08")


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def bhavcopy(day: pd.Timestamp) -> pd.DataFrame:
    """NSE F&O bhavcopy for one session, normalised across format eras."""
    if day >= NEW_FORMAT_FROM:
        url = (
            "https://archives.nseindia.com/content/fo/"
            f"BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"
        )
        raw = fetch(url)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            name = z.namelist()[0]
            df = pd.read_csv(z.open(name), low_memory=False)
        out = pd.DataFrame({
            "symbol": df["TckrSymb"],
            "expiry": pd.to_datetime(df["XpryDt"]).dt.date.astype(str),
            "strike": df["StrkPric"].astype(float),
            "option_type": df["OptnTp"],
            "open": df["OpnPric"].astype(float),
            "high": df["HghPric"].astype(float),
            "low": df["LwPric"].astype(float),
            "close": df["ClsPric"].astype(float),
            "contracts": df["TtlTradgVol"].astype(float),
            "oi": df["OpnIntrst"].astype(float),
            "underlying_close": df["UndrlygPric"].astype(float),
        })
    else:
        mon = day.strftime("%b").upper()
        url = (
            "https://archives.nseindia.com/content/historical/"
            f"DERIVATIVES/{day:%Y}/{mon}/fo{day:%d}{mon}{day:%Y}bhav.csv.zip"
        )
        raw = fetch(url)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            name = z.namelist()[0]
            df = pd.read_csv(z.open(name), low_memory=False)
        out = pd.DataFrame({
            "symbol": df["SYMBOL"],
            "expiry": pd.to_datetime(df["EXPIRY_DT"], format="mixed").dt.date.astype(str),
            "strike": df["STRIKE_PR"].astype(float),
            "option_type": df["OPTION_TYP"],
            "open": df["OPEN"].astype(float),
            "high": df["HIGH"].astype(float),
            "low": df["LOW"].astype(float),
            "close": df["CLOSE"].astype(float),
            "contracts": df["CONTRACTS"].astype(float),
            "oi": df["OPEN_INT"].astype(float),
            "underlying_close": float("nan"),
        })
    return out[out["option_type"].isin(["CE", "PE"])]


def sample_sessions(spot: pd.DataFrame) -> list[str]:
    days = sorted(spot["timestamp"].dt.date.astype(str).unique())
    rng = random.Random(SEED)
    picked: list[str] = []
    for year, n in PER_YEAR.items():
        pool = [
            d for d in days
            if d.startswith(str(year)) and not d.startswith("2024-08")
        ]
        picked.extend(sorted(rng.sample(pool, n)))
    return sorted(picked)


def reconcile_day(day: str, curated_dir: Path, spot: pd.DataFrame) -> dict:
    expiries = sorted(p.stem for p in (curated_dir / "NIFTY").glob("*.parquet"))
    expiry = next(e for e in expiries if e >= day)
    opts = pd.read_parquet(curated_dir / "NIFTY" / f"{expiry}.parquet")
    opts = opts[opts["timestamp"].dt.date.astype(str) == day]
    agg = (
        opts.sort_values("timestamp")
        .groupby(["strike", "option_type"])
        .agg(o=("open", "first"), h=("high", "max"), l=("low", "min"),
             c=("close", "last"), v=("volume", "sum"),
             oi=("open_interest", "last"))
        .reset_index()
    )
    bhav = bhavcopy(pd.Timestamp(day))
    bhav = bhav[(bhav["symbol"] == "NIFTY") & (bhav["expiry"] == expiry)]
    m = agg.merge(bhav, on=["strike", "option_type"], how="inner",
                  suffixes=("_pub", "_bhav"))
    traded = m[m["contracts"] > 0]
    result: dict = {
        "day": day,
        "expiry": expiry,
        "contracts_matched": int(len(m)),
        "contracts_traded": int(len(traded)),
    }
    for pub, bcol in [("o", "open"), ("h", "high"), ("l", "low")]:
        result[f"{pub}_exact_share"] = round(
            float(((traded[pub] - traded[bcol]).abs() <= 0.05).mean()), 4
        )
    result["close_median_abs_diff"] = round(
        float((traded["c"] - traded["close"]).abs().median()), 2
    )
    vol_ratio = (traded["v"] / traded["contracts"]).median()
    result["volume_ratio_median_implied_lot"] = round(float(vol_ratio), 3)
    result["volume_ratio_within_1pct_share"] = round(
        float((((traded["v"] / traded["contracts"]) - vol_ratio).abs()
               <= 0.01 * vol_ratio).mean()), 4
    )
    oi_ok = traded[traded["oi_bhav"] > 0]
    result["oi_median_ratio"] = round(
        float((oi_ok["oi_pub"] / oi_ok["oi_bhav"]).median()), 4
    )
    spot_day = spot[spot["timestamp"].dt.date.astype(str) == day]
    official = bhav["underlying_close"].dropna()
    result["spot_close_diff"] = (
        round(float(spot_day["close"].iloc[-1] - official.iloc[0]), 2)
        if len(official) and len(spot_day) else None
    )
    result["pass_original_gate"] = bool(
        result["o_exact_share"] >= 0.99
        and result["h_exact_share"] >= 0.99
        and result["l_exact_share"] >= 0.99
        and result["volume_ratio_within_1pct_share"] >= 0.99
        and abs(result["oi_median_ratio"] - 1.0) <= 0.02
    )
    liquid = traded[traded["contracts"] >= 100]
    result["liquid_contracts"] = int(len(liquid))
    for pub, bcol in [("o", "open"), ("h", "high"), ("l", "low")]:
        result[f"{pub}_exact_share_liquid"] = round(
            float(((liquid[pub] - liquid[bcol]).abs() <= 0.05).mean()), 4
        )
    liq_ratio = liquid["v"] / liquid["contracts"]
    result["volume_ratio_within_2pct_share_liquid"] = round(
        float(((liq_ratio - vol_ratio).abs() <= 0.02 * vol_ratio).mean()), 4
    )
    if day < "2025-01-01":
        result["era"] = "trade_bars"
        result["pass"] = bool(
            result["o_exact_share_liquid"] >= 0.99
            and result["h_exact_share_liquid"] >= 0.99
            and result["l_exact_share_liquid"] >= 0.99
            and result["volume_ratio_within_2pct_share_liquid"] >= 0.98
            and abs(result["oi_median_ratio"] - 1.0) <= 0.02
        )
    else:
        result["era"] = "snapshot_bars"
        result["pass"] = bool(
            result["close_median_abs_diff"] <= 1.00
            and result["volume_ratio_within_1pct_share"] >= 0.99
        )
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data/research/options_divergence")
    args = ap.parse_args()
    data_dir = Path(args.data_dir)
    curated_dir = data_dir / "curated"
    spot = pd.read_parquet(curated_dir / "spot" / "NIFTY.parquet")

    sessions = sample_sessions(spot)
    print(f"sampled sessions (seed {SEED}): {sessions}")
    results = []
    for day in sessions:
        r = reconcile_day(day, curated_dir, spot)
        results.append(r)
        print(f"{r['day']} exp {r['expiry']} [{r['era']}]: matched "
              f"{r['contracts_matched']} O/H/L exact(liq) "
              f"{r['o_exact_share_liquid']}/{r['h_exact_share_liquid']}/"
              f"{r['l_exact_share_liquid']} lot~"
              f"{r['volume_ratio_median_implied_lot']} OI {r['oi_median_ratio']} "
              f"closeDiff {r['close_median_abs_diff']} "
              f"-> {'PASS' if r['pass'] else 'FAIL'} "
              f"(original gate: {'PASS' if r['pass_original_gate'] else 'FAIL'})")

    failures = [r["day"] for r in results if not r["pass"]]
    report = {
        "seed": SEED,
        "sessions": results,
        "failures": failures,
        "gate": "PASS" if len(failures) <= 2 else "FAIL",
    }
    out = data_dir / "reconciliation.json"
    out.write_text(json.dumps(report, indent=2))
    print(f"\ngate: {report['gate']} ({len(failures)} failing sessions)")
    print(f"report: {out}")
    if report["gate"] == "FAIL":
        raise SystemExit("reconciliation gate FAILED")


if __name__ == "__main__":
    main()
