#!/usr/bin/env python3
"""H-OPT-1 Phase 0: pull the public NIFTY 1-minute options set and curate it.

Source: Hugging Face `YuktK86/india-index-options-1m` (CC-BY-NC 4.0).
Raw files are re-pullable, so git carries only the manifest this script
writes (per-file SHA-256, row counts, duplicates removed) -- see spec §8.

Curation is deliberately minimal: drop exact-duplicate rows on
(timestamp, strike, option_type) and verify that every duplicate group is
value-identical (a conflicting duplicate is a data-integrity failure, not
something to silently resolve). No strike filtering: Phase 1 decides what
it needs.

Usage:
    python pull_public.py --data-dir data/research/options_divergence
"""

from __future__ import annotations

import argparse
import hashlib
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

HF_REPO = "YuktK86/india-index-options-1m"
HF_API = f"https://huggingface.co/api/datasets/{HF_REPO}"
HF_RESOLVE = f"https://huggingface.co/datasets/{HF_REPO}/resolve/main"
KEEP_COLS = [
    "timestamp", "strike", "option_type",
    "open", "high", "low", "close", "volume", "open_interest",
]


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def download(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        try:
            pq.read_metadata(dest)
            return
        except Exception:
            dest.unlink()  # partial/corrupt from an interrupted run
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=300) as r, open(part, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    pq.read_metadata(part)
    part.rename(dest)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def curate_options(raw: Path, dest: Path) -> dict:
    df = pq.read_table(raw).to_pandas()
    rows_in = len(df)
    df = df[KEEP_COLS].copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    keys = ["timestamp", "strike", "option_type"]
    dup_mask = df.duplicated(subset=keys, keep=False)
    conflicts = 0
    if dup_mask.any():
        groups = (
            df[dup_mask]
            .groupby(keys)[["open", "high", "low", "close", "volume", "open_interest"]]
            .nunique()
        )
        conflicts = int((groups.max(axis=1) > 1).sum())
    df = df.drop_duplicates(subset=keys, keep="first").sort_values(keys)
    dest.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(dest, compression="zstd", index=False)
    days = sorted(df["timestamp"].dt.date.astype(str).unique())
    return {
        "rows_in": rows_in,
        "rows_out": len(df),
        "duplicate_rows_removed": rows_in - len(df),
        "conflicting_duplicate_groups": conflicts,
        "trading_days": len(days),
        "first_day": days[0] if days else None,
        "last_day": days[-1] if days else None,
        "strikes": int(df["strike"].nunique()),
    }


def curate_spot(raw: Path, dest: Path) -> dict:
    df = pq.read_table(raw).to_pandas()
    rows_in = len(df)
    df = df[["timestamp", "open", "high", "low", "close"]].copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df.drop_duplicates(subset=["timestamp"], keep="first").sort_values("timestamp")
    dest.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(dest, compression="zstd", index=False)
    days = sorted(df["timestamp"].dt.date.astype(str).unique())
    return {
        "rows_in": rows_in,
        "rows_out": len(df),
        "duplicate_rows_removed": rows_in - len(df),
        "trading_days": len(days),
        "first_day": days[0] if days else None,
        "last_day": days[-1] if days else None,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data/research/options_divergence")
    ap.add_argument("--underlying", default="NIFTY")
    args = ap.parse_args()
    data_dir = Path(args.data_dir)
    raw_dir = data_dir / "raw"
    curated_dir = data_dir / "curated"

    info = fetch_json(HF_API)
    siblings = [s["rfilename"] for s in info["siblings"]]
    opt_files = sorted(
        s for s in siblings if s.startswith(f"options/{args.underlying}/")
    )
    spot_file = f"index/{args.underlying}.parquet"
    print(f"{args.underlying}: {len(opt_files)} expiry files")

    manifest: dict = {
        "source": HF_REPO,
        "licence": "CC-BY-NC 4.0",
        "pulled_at_utc": datetime.now(timezone.utc).isoformat(),
        "underlying": args.underlying,
        "files": {},
    }

    total_conflicts = 0
    for rel in opt_files:
        raw = raw_dir / rel
        download(f"{HF_RESOLVE}/{rel}", raw)
        expiry = Path(rel).stem
        dest = curated_dir / args.underlying / f"{expiry}.parquet"
        stats = curate_options(raw, dest)
        stats["raw_sha256"] = sha256(raw)
        stats["raw_bytes"] = raw.stat().st_size
        stats["curated_bytes"] = dest.stat().st_size
        manifest["files"][rel] = stats
        total_conflicts += stats["conflicting_duplicate_groups"]
        print(f"  {expiry}: {stats['rows_out']} rows, "
              f"{stats['duplicate_rows_removed']} dups removed, "
              f"{stats['trading_days']} days")

    raw_spot = raw_dir / spot_file
    download(f"{HF_RESOLVE}/{spot_file}", raw_spot)
    spot_dest = curated_dir / "spot" / f"{args.underlying}.parquet"
    spot_stats = curate_spot(raw_spot, spot_dest)
    spot_stats["raw_sha256"] = sha256(raw_spot)
    spot_stats["raw_bytes"] = raw_spot.stat().st_size
    spot_stats["curated_bytes"] = spot_dest.stat().st_size
    manifest["files"][spot_file] = spot_stats

    manifest["totals"] = {
        "expiry_files": len(opt_files),
        "option_rows_out": sum(
            v["rows_out"] for k, v in manifest["files"].items()
            if k.startswith("options/")
        ),
        "conflicting_duplicate_groups": total_conflicts,
    }
    manifest_path = data_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2))
    print(json.dumps(manifest["totals"], indent=2))
    print(f"manifest: {manifest_path}")
    if total_conflicts:
        raise SystemExit(f"FAIL: {total_conflicts} conflicting duplicate groups")


if __name__ == "__main__":
    main()
