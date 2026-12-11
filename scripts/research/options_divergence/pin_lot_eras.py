#!/usr/bin/env python3
"""Pin NIFTY lot-size eras empirically (H-OPT-1 Phase 1, report §4.3).

For sampled sessions, the lot size is the median ratio of public-set
quantity to Bhavcopy contracts (Phase 0 reconciliation). This script
samples one session per month across the research window, detects lot
changes, and bisects the changeover to the exact session. Output:
reports/options_divergence/lot_eras.json. Nothing is hardcoded from
memory; every boundary is measured.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from reconcile import bhavcopy  # noqa: E402


def implied_lot(day: str, curated_dir: Path) -> float | None:
    expiries = sorted(p.stem for p in (curated_dir / "NIFTY").glob("*.parquet"))
    later = [e for e in expiries if e >= day]
    if not later:
        return None
    expiry = later[0]
    opts = pd.read_parquet(curated_dir / "NIFTY" / f"{expiry}.parquet")
    opts = opts[opts["timestamp"].dt.date.astype(str) == day]
    if opts.empty:
        return None
    agg = opts.groupby(["strike", "option_type"])["volume"].sum().reset_index()
    bhav = bhavcopy(pd.Timestamp(day))
    bhav = bhav[(bhav["symbol"] == "NIFTY") & (bhav["expiry"] == expiry)
                & (bhav["contracts"] >= 100)]
    m = agg.merge(bhav, on=["strike", "option_type"], how="inner")
    if len(m) < 20:
        return None
    return float((m["volume"] / m["contracts"]).median())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data/research/options_divergence")
    ap.add_argument("--out", default="reports/options_divergence/lot_eras.json")
    args = ap.parse_args()
    curated_dir = Path(args.data_dir) / "curated"
    spot = pd.read_parquet(curated_dir / "spot" / "NIFTY.parquet")
    days = sorted(spot["timestamp"].dt.date.astype(str).unique())

    monthly = {}
    for d in days:
        monthly.setdefault(d[:7], []).append(d)
    samples = {m: ds[len(ds) // 2] for m, ds in sorted(monthly.items())}

    measured = {}
    for month, day in samples.items():
        lot = implied_lot(day, curated_dir)
        if lot is not None:
            measured[day] = round(lot)
            print(f"{day}: lot {measured[day]}")

    ordered = sorted(measured.items())
    eras = []
    for (d0, l0), (d1, l1) in zip(ordered, ordered[1:]):
        if l0 == l1:
            continue
        # Bisect sessions between d0 and d1 for the exact changeover.
        between = [d for d in days if d0 < d < d1]
        lo, hi = 0, len(between) - 1
        change_day = d1
        while lo <= hi:
            mid = (lo + hi) // 2
            lot = implied_lot(between[mid], curated_dir)
            if lot is None:
                break
            if round(lot) == l1:
                change_day = between[mid]
                hi = mid - 1
            else:
                lo = mid + 1
        eras.append({"from": change_day, "lot": l1, "previous_lot": l0,
                     "previous_sample": d0})
        print(f"changeover: lot {l0} -> {l1} on {change_day}")

    first_day, first_lot = ordered[0]
    result = {
        "underlying": "NIFTY",
        "method": "median public-quantity / bhavcopy-contracts ratio, "
                  "monthly samples bisected to the session",
        "eras": [{"from": first_day, "lot": first_lot}] + eras,
        "monthly_samples": measured,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
