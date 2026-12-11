#!/usr/bin/env python3
"""H-OPT-1 Phase 1: build residual-divergence features + zone events.

Writes per-expiry feature parquet under <data-dir>/features/NIFTY/ and a
zone-event table <data-dir>/features/zone_events.parquet. Prints coverage
only -- no forward returns are computed in Phase 1 (spec §9); event
*counts* are plumbing, event *outcomes* are Phase 2.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from algotrade.research.options_divergence.features import build_features  # noqa: E402
from algotrade.research.options_divergence.zones import (  # noqa: E402
    base_zones_asof, daily_bars, touch_events, zones_asof,
)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data/research/options_divergence")
    ap.add_argument("--from-expiry", default="2021-01-01")
    ap.add_argument("--to-expiry", default="2026-12-31")
    args = ap.parse_args()
    data_dir = Path(args.data_dir)
    curated = data_dir / "curated"
    out_dir = data_dir / "features" / "NIFTY"
    out_dir.mkdir(parents=True, exist_ok=True)

    spot = pd.read_parquet(curated / "spot" / "NIFTY.parquet")
    expiries = sorted(
        p.stem for p in (curated / "NIFTY").glob("*.parquet")
        if args.from_expiry <= p.stem <= args.to_expiry
    )
    print(f"expiries: {len(expiries)}")

    total_minutes = total_eligible = total_resid3 = 0
    for expiry in expiries:
        opts = pd.read_parquet(curated / "NIFTY" / f"{expiry}.parquet")
        days = sorted(opts["timestamp"].dt.date.astype(str).unique())
        spot_e = spot[spot["timestamp"].dt.date.astype(str).isin(days)]
        feats = build_features(opts, spot_e, expiry)
        feats.to_parquet(out_dir / f"{expiry}.parquet", compression="zstd",
                         index=False)
        total_minutes += len(feats)
        total_eligible += int(feats["eligible_atm"].sum())
        total_resid3 += int(feats["resid3_atm"].notna().sum())
        print(f"  {expiry}: {len(feats)} minutes, "
              f"eligible {int(feats['eligible_atm'].sum())}, "
              f"resid3 {int(feats['resid3_atm'].notna().sum())}")

    print(f"\ntotal minutes {total_minutes}, eligible {total_eligible} "
          f"({total_eligible / max(total_minutes, 1):.1%}), "
          f"resid3 valid {total_resid3}")

    daily = daily_bars(spot)
    for label, builder in [("swing", zones_asof), ("base", base_zones_asof)]:
        events = []
        for date in daily["date"]:
            zones = builder(daily, date)
            if not zones:
                continue
            day_minutes = spot[spot["timestamp"].dt.date.astype(str) == date]
            events.extend(touch_events(day_minutes, zones, date))
        ev = pd.DataFrame(events)
        ev_path = data_dir / "features" / f"zone_events_{label}.parquet"
        ev.to_parquet(ev_path, compression="zstd", index=False)
        print(f"\n[{label}] zone-touch events: {len(ev)}")
        if len(ev):
            ev["year"] = ev["date"].str[:4]
            print(ev.groupby("year").size().to_string())
            dev = ev[ev["date"] < "2024-01-01"]
            print(f"[{label}] development-era (2021-2023) events: {len(dev)}")
        print(f"[{label}] events: {ev_path}")


if __name__ == "__main__":
    main()
