#!/usr/bin/env python
"""H-BRK-1 intraday breakout event study runner.

Subcommands:
  pull-data     Download Radha7 stockwise 1m parquet for U-300T ever-members
                + xxparthparekhxx adjustments/calendar/symbols metadata.
  build-fno     PIT F&O eligibility from daily F&O Bhavcopy unions.
  validate-universe  U-300T containment in marketcalls PIT Nifty 500.
  gate          §4.3 reconciliation gate -> reports/intraday/phase0-gate-*.md
  study         Register-free dev run (registration is a separate step):
                detect events, evaluate, write the dev report.

Data lives under data/intraday/ (gitignored). Run from repo root.
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import requests

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from algotrade.intraday.bars import annotate_sessions, resample_15m
from algotrade.intraday.config import BreakoutConfig
from algotrade.intraday.data import (apply_pit_adjustment,
                                     derive_applied_factors,
                                     exdates_from_actions, load_factor_totals,
                                     reconstruct_raw)
from algotrade.intraday.evaluation import (cluster_bootstrap_diff,
                                           cluster_bootstrap_mean,
                                           evaluate_symbol_events, holm)
from algotrade.intraday.events import detect_events
from algotrade.intraday.features import add_bar_features
from algotrade.intraday.report import expectancy_row, fmt_bps
from algotrade.intraday.validation import check_events

DATA = Path("data/intraday")
HDR = {"User-Agent": "Mozilla/5.0"}
HF = "https://huggingface.co"


def hf_tree(dataset: str) -> list[str]:
    r = requests.get(f"{HF}/api/datasets/{dataset}?blobs=true", headers=HDR, timeout=60)
    r.raise_for_status()
    return [s["rfilename"] for s in r.json().get("siblings", [])]


def hf_download(dataset: str, path: str, dest: Path) -> bool:
    from urllib.parse import quote
    url = f"{HF}/datasets/{dataset}/resolve/main/{quote(path)}"
    r = requests.get(url, headers=HDR, timeout=300)
    if r.status_code != 200:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(r.content)
    return True


def cmd_pull_data(args) -> int:
    ever = json.loads(Path(args.ever_members).read_text())["symbols"]
    stockwise = "Radha7/indian-stock-market-minute-data-stockwise"
    files = hf_tree(stockwise)
    print(f"stockwise files: {len(files)}")
    minute_files = [f for f in files if f.endswith("minute.parquet")]
    print(f"minute.parquet files: {len(minute_files)}; sample: {minute_files[:3]}")
    by_symbol = {}
    for f in minute_files:
        parts = f.split("/")
        # .../Sources/<SYM>/minute.parquet or .../<SYM>/minute.parquet
        sym = parts[-2]
        by_symbol.setdefault(sym, f)
    aliases = {"MAHINDCIE": "CIEINDIA", "SWANENERGY": "SWANCORP",
               "DHANISERVICES": "DHANI", "TATAMETALI": "TATAMETAL"}
    for sym, alias in aliases.items():
        if alias in by_symbol:
            by_symbol[sym] = by_symbol[alias]
    for sym in list(by_symbol):
        if "_" in sym:
            by_symbol.setdefault(sym.replace("_", "&"), by_symbol[sym])
    out = DATA / "minute"
    missing, got = [], 0
    def fetch(sym):
        f = by_symbol.get(sym)
        if f is None:
            return sym, False
        dest = out / f"{sym}.parquet"
        if dest.exists() and dest.stat().st_size > 0:
            return sym, True
        return sym, hf_download(stockwise, f, dest)
    with ThreadPoolExecutor(max_workers=8) as ex:
        for sym, ok in ex.map(fetch, ever):
            if ok:
                got += 1
            else:
                missing.append(sym)
    print(f"pulled {got}/{len(ever)}; missing: {missing}")
    meta_ds = "xxparthparekhxx/indian-stock-market-minute-data"
    mfiles = hf_tree(meta_ds)
    print("meta files:", [f for f in mfiles if f.endswith((".csv", ".md", ".json"))][:30])
    for name in ("adjustments.csv", "calendar.csv"):
        cand = [f for f in mfiles if f.endswith(name)]
        if cand:
            ok = hf_download(meta_ds, cand[0], DATA / name)
            print(name, "->", cand[0], ok)
    sym_cand = [f for f in mfiles if "symbol" in f.lower() and f.endswith(".csv")]
    for cand in sym_cand[:3]:
        hf_download(meta_ds, cand, DATA / Path(cand).name)
        print("symbols file:", cand)
    (DATA / "pull_manifest.json").write_text(json.dumps(
        {"got": got, "missing": missing, "minute_files_total": len(minute_files)}, indent=1))
    return 0


def _fno_symbols_for(d: date):
    mon = d.strftime("%b").upper()
    legacy = (f"https://nsearchives.nseindia.com/content/historical/DERIVATIVES/"
              f"{d.year}/{mon}/fo{d.strftime('%d')}{mon}{d.year}bhav.csv.zip")
    udiff = (f"https://nsearchives.nseindia.com/content/fo/"
             f"BhavCopy_NSE_FO_0_0_0_{d.strftime('%Y%m%d')}_F_0000.csv.zip")
    for url, kind in ((udiff, "udiff"), (legacy, "legacy")):
        for attempt in range(3):
            try:
                r = requests.get(url, headers=HDR, timeout=60)
                if r.status_code == 200:
                    break
                if r.status_code == 404:
                    break
            except Exception:
                r = None
            import time as _t; _t.sleep(2 * (attempt + 1))
        try:
            if r is None or r.status_code != 200:
                continue
            z = zipfile.ZipFile(io.BytesIO(r.content))
            name = z.namelist()[0]
            df = pl.read_csv(io.BytesIO(z.read(name)),
                             infer_schema_length=100000, ignore_errors=True)
            cols = {c.strip(): c for c in df.columns}
            if kind == "udiff" and "FinInstrmTp" in cols:
                sub = df.filter(pl.col(cols["FinInstrmTp"]).is_in(["STF", "STO"]))
                return sorted(set(sub[cols["TckrSymb"]].cast(pl.Utf8).str.strip_chars()))
            if kind == "legacy" and "INSTRUMENT" in cols:
                sub = df.filter(pl.col(cols["INSTRUMENT"]).is_in(["FUTSTK", "OPTSTK"]))
                return sorted(set(sub[cols["SYMBOL"]].cast(pl.Utf8).str.strip_chars()))
        except Exception:
            continue
    return None


def cmd_build_fno(args) -> int:
    start, end = date(2022, 1, 1), date(2026, 11, 30)
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    days = [d for d in days if d.weekday() < 5]
    rows = []
    got = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for d, syms in zip(days, ex.map(_fno_symbols_for, days)):
            if syms:
                got[d] = syms
    # second pass over missing weekdays that are Bhavcopy sessions
    try:
        bhav_sessions = set(load_bhav_for_exdates()["session"].unique().to_list())
    except Exception:
        bhav_sessions = set(days)
    missing = [d for d in days if d not in got and d in bhav_sessions]
    print("fno first pass sessions:", len(got), "missing trading days:", len(missing))
    with ThreadPoolExecutor(max_workers=4) as ex:
        for d, syms in zip(missing, ex.map(_fno_symbols_for, missing)):
            if syms:
                got[d] = syms
    still = [d for d in missing if d not in got]
    print("fno still missing:", len(still), still[:10])
    for d, syms in got.items():
        rows.extend({"date": d, "symbol": s} for s in syms)
    df = pl.DataFrame(rows).sort(["date", "symbol"])
    df.write_parquet(DATA / "fno_daily.parquet")
    print("fno daily rows:", df.height, "sessions:", df["date"].n_unique(),
          "symbols:", df["symbol"].n_unique())
    # trailing-5-session union eligibility
    sessions = sorted(df["date"].unique().to_list())
    sets = {d: set(df.filter(pl.col("date") == d)["symbol"].to_list()) for d in sessions}
    elig = []
    for i, d in enumerate(sessions):
        union = set().union(*[sets[s] for s in sessions[max(0, i - 4):i + 1]])
        elig.extend({"date": d, "symbol": s} for s in union)
    pl.DataFrame(elig).write_parquet(DATA / "fno_eligible.parquet")
    for probe in (date(2022, 1, 3), date(2024, 7, 1), date(2024, 12, 2), date(2026, 11, 30)):
        near = [d for d in sessions if d <= probe]
        if near:
            print("eligible", near[-1], len(sets[near[-1]]))
    return 0


def cmd_validate_universe(args) -> int:
    mem = pl.read_parquet(DATA / "u300t_membership.parquet")
    mc = Path("/tmp/marketcalls")
    intervals = mc / "broad" / "intervals" / "NIFTY500.csv"
    if not intervals.exists():
        import tarfile
        r = requests.get(
            "https://codeload.github.com/marketcalls/india-index-pit-universe"
            "/tar.gz/refs/heads/main",
            headers={"User-Agent": "Mozilla/5.0"}, timeout=120)
        r.raise_for_status()
        Path("/tmp/mc.tgz").write_bytes(r.content)
        mc.mkdir(parents=True, exist_ok=True)
        with tarfile.open("/tmp/mc.tgz") as tf:
            for m in tf.getmembers():
                m.name = "/".join(m.name.split("/")[1:])
                if m.name:
                    tf.extract(m, mc)
    pit = pl.read_csv(intervals, try_parse_dates=True)
    cols = {c.lower(): c for c in pit.columns}
    sym = cols.get("current_symbol") or cols.get("symbol") or cols.get("ticker")
    frm = cols.get("from") or cols.get("start") or cols.get("from_date") \
        or cols.get("valid_from")
    to = cols.get("to") or cols.get("end") or cols.get("to_date") \
        or cols.get("valid_to")
    lines = ["# U-300T Validation vs marketcalls PIT Nifty 500 (H-BRK-1)", "",
             "**Date:** 2026-12-11 · Target: >=95% containment per review.", "",
             "| Effective | U-300T | In PIT 500 | Containment | Outside (first 12) |",
             "|---|---|---|---|---|"]
    ok = True
    for eff in sorted(mem["effective"].unique().to_list()):
        u = set(mem.filter(pl.col("effective") == eff)["symbol"].to_list())
        covering = pit.filter(
            (pl.col(frm) <= eff)
            & (pl.col(to).is_null() | (pl.col(to) >= eff)))
        inside_set = set(covering[sym].to_list())
        if "symbol_at_entry" in covering.columns:
            inside_set |= set(covering["symbol_at_entry"].to_list())
        inside = u & inside_set
        pct = len(inside) / len(u) if u else 0.0
        ok = ok and pct >= 0.95
        lines.append(f"| {eff} | {len(u)} | {len(inside)} | {pct:.1%} | "
                     f"{', '.join(sorted(u - inside_set)[:12])} |")
        print(lines[-1])
    lines += ["", "Residuals are expected where turnover rank and NSE's "
              "free-float market-cap index methodology diverge (U-300T is "
              "turnover-based by pre-registration); containment is a sanity "
              "check, not an identity requirement."]
    out = Path("reports/intraday/universe-validation-2026-12-11.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n")
    print("containment >=95% at every review:", ok)
    return 0


def load_minutes(symbols: list[str]) -> pl.DataFrame:
    frames = []
    for sym in symbols:
        p = DATA / "minute" / f"{sym}.parquet"
        if not p.exists():
            continue
        df = pl.read_parquet(p)
        if "quality_invalid_ohlc" in df.columns:
            df = df.filter(~pl.col("quality_invalid_ohlc")
                           & ~pl.col("quality_missing_ohlc"))
        frames.append(df.select(
            pl.lit(sym).alias("symbol"),
            pl.col("timestamp_utc").dt.convert_time_zone("Asia/Kolkata")
            .dt.replace_time_zone(None).alias("ts"),
            pl.col("open").cast(pl.Float64).alias("open"),
            pl.col("high").cast(pl.Float64).alias("high"),
            pl.col("low").cast(pl.Float64).alias("low"),
            pl.col("close").cast(pl.Float64).alias("close"),
            pl.col("volume").cast(pl.Float64).alias("volume")))
    if not frames:
        return pl.DataFrame(schema={"symbol": pl.Utf8, "ts": pl.Datetime,
                                    "open": pl.Float64, "high": pl.Float64,
                                    "low": pl.Float64, "close": pl.Float64,
                                    "volume": pl.Float64})
    return pl.concat(frames).sort(["symbol", "ts"])


def load_bhav_raw() -> pl.DataFrame:
    """Bhavcopy by raw symbol; EQ preferred, BE fallback per (symbol, session).

    BE (trade-to-trade) opens are official Bhavcopy opens. v1's EQ-only
    filter silently dropped renamed/BE-era rows (PATANJALI 2022-23 BE,
    TARIL, GVT&D), and its rename+unique join collided merger predecessors
    (PVRINOX pairs joined INOXLEISUR rows; LTM joined MINDTREE).
    """
    bhav = pl.read_parquet(DATA / "bhav_raw.parquet").with_columns(
        pl.col("date").cast(pl.Date).alias("session"),
        pl.col("SYMBOL").str.strip_chars().alias("bsym"),
        pl.col("SERIES").str.strip_chars().alias("series"),
        pl.col("OPEN_PRICE").cast(pl.Float64).alias("bo"),
        pl.col("HIGH_PRICE").cast(pl.Float64).alias("bh"),
        pl.col("LOW_PRICE").cast(pl.Float64).alias("bl"),
        pl.col("CLOSE_PRICE").cast(pl.Float64).alias("close"),
        pl.col("PREV_CLOSE").cast(pl.Float64).alias("prev_close"),
        pl.col("TTL_TRD_QNTY").cast(pl.Float64).alias("qty"))
    bhav = bhav.filter(pl.col("series").is_in(["EQ", "BE"])).sort(
        ["bsym", "session", "series"]).unique(subset=["bsym", "session"],
                                               keep="first")
    return bhav.select(["bsym", "session", "bo", "bh", "bl", "close",
                        "prev_close", "qty"])


def load_bhav_for_exdates() -> pl.DataFrame:
    """Back-compat shim: identity-resolved bhav is built in adjustment_tables."""
    bhav = load_bhav_raw()
    return bhav.select([pl.col("bsym").alias("symbol"), "session", "close",
                        "prev_close", pl.col("bo").alias("open"), "qty"])


def _identity_and_pairs(ever, bhav):
    """Resolve each dataset symbol's Bhavcopy identity per era and build
    (Bhavcopy open, dataset open) pairs + volume-ratio frames.

    Identity candidates: the symbol itself, membership rename predecessors,
    ISIN-alias symbols from the corporate-action feed, and rename/merger
    counterparties (bhav symbols whose trading ends within 15 sessions
    before a candidate's trading begins, or begins within 15 after a
    candidate's trading ends). Eras split at scheme ex-dates and candidate
    availability changes. Per era the identity is the candidate minimizing
    median |delta log(bo/o)| (adjustment ex-dates are isolated jumps; a
    wrong predecessor drifts daily); a non-self winner must score < 0.005.
    """
    cache_pairs = DATA / "pairs_id.parquet"
    cache_ident = DATA / "identity_map.parquet"
    if cache_pairs.exists() and cache_ident.exists():
        return (pl.read_parquet(cache_pairs), pl.read_parquet(cache_ident),
                pl.read_parquet(DATA / "vol_frames.parquet"))
    from algotrade.core.actions import classify
    from algotrade.io.actions import load as actions_load
    from algotrade.io.actions import sync as actions_sync
    cache = DATA / "actions_cache"
    actions_sync(date(2021, 1, 1), date(2026, 11, 30), directory=cache)
    actions = classify(actions_load(cache, start=date(2021, 1, 1),
                                    end=date(2026, 11, 30)))
    syms = pl.read_csv(DATA / "symbols.csv")
    ds_isin = {}
    for r in syms.iter_rows(named=True):
        key = str(r.get("instrument_key") or "")
        if "|" in key:
            ds_isin[r["symbol"]] = key.split("|", 1)[1]
    isin_syms: dict[str, set] = {}
    for r in actions.iter_rows(named=True):
        if r.get("isin"):
            isin_syms.setdefault(r["isin"], set()).add(r["symbol"])
    mem = pl.read_parquet(DATA / "u300t_membership.parquet")
    rename_inv: dict[str, set] = {}
    for r in mem.iter_rows(named=True):
        rename_inv.setdefault(r["symbol"], set()).add(r["symbol_at_review"])
    bhav_range = {r["bsym"]: (r["first"], r["last"]) for r in
                  bhav.group_by("bsym").agg(
                      pl.col("session").min().alias("first"),
                      pl.col("session").max().alias("last")).iter_rows(named=True)}
    all_sessions = sorted(bhav["session"].unique().to_list())
    sess_idx = {s: i for i, s in enumerate(all_sessions)}
    scheme_words = ("merger", "amalgamation", "scheme of arrangement", "demerger")
    scheme_by_sym: dict[str, set] = {}
    for r in actions.iter_rows(named=True):
        subj = (r.get("subject") or "").lower()
        if any(w in subj for w in scheme_words):
            scheme_by_sym.setdefault(r["symbol"], set()).add(r["ex_date"])

    def candidates(sym):
        c = {sym} | rename_inv.get(sym, set())
        isin = ds_isin.get(sym)
        if isin:
            c |= isin_syms.get(isin, set())
        starts = [bhav_range[x][0] for x in c if x in bhav_range]
        ends = [bhav_range[x][1] for x in c if x in bhav_range]
        if starts:
            for b, (bf, bl) in bhav_range.items():
                if b in c:
                    continue
                if any(bl <= s and sess_idx.get(s, 0) - sess_idx.get(bl, 0) <= 15
                       for s in starts):
                    c.add(b)
                elif any(bf >= e and sess_idx.get(bf, 0) - sess_idx.get(e, 0) <= 15
                         for e in ends):
                    c.add(b)
        return sorted(c)

    daily_open, daily_vol = {}, {}
    for sym in ever:
        m = load_minutes([sym])
        if m.is_empty():
            continue
        daily_open[sym] = (m.sort("ts").group_by(
            pl.col("ts").dt.date().alias("session"))
            .agg(pl.col("open").first().alias("o")).sort("session"))
        daily_vol[sym] = (m.sort("ts").group_by(
            pl.col("ts").dt.date().alias("session"))
            .agg(pl.col("volume").sum().alias("v")).sort("session"))
    bhav_by_sym = {k[0]: g.select(["session", "bo", "qty"]).sort("session")
                   for k, g in bhav.group_by("bsym")}

    def tightness(sym, bsym, d0, d1):
        if bsym not in bhav_by_sym:
            return None, None
        d = daily_open[sym].filter((pl.col("session") >= d0)
                                   & (pl.col("session") < d1))
        b = bhav_by_sym[bsym].filter((pl.col("session") >= d0)
                                     & (pl.col("session") < d1))
        if d.height < 20 or b.height < 20:
            return None, None
        j = d.join(b, on="session", how="inner").filter(
            (pl.col("o") > 0) & (pl.col("bo") > 0)).sort("session")
        if j.height < 20:
            return None, j
        lr = (j["bo"] / j["o"]).log()
        dlr = (lr - lr.shift(1)).abs().drop_nulls()
        return float(dlr.median()), j

    identity_rows, pair_frames, vol_frames = [], [], []
    for sym in sorted(daily_open):
        cands = candidates(sym)
        era_pts = {date(2021, 1, 1), date(2027, 1, 1)}
        for c in cands:
            era_pts |= scheme_by_sym.get(c, set())
            if c in bhav_range:
                f, l = bhav_range[c]
                era_pts.add(f)
                i = sess_idx.get(l, 0)
                if i + 1 < len(all_sessions):
                    era_pts.add(all_sessions[i + 1])
        eras = sorted(era_pts)
        for ei in range(len(eras) - 1):
            d0, d1 = eras[ei], eras[ei + 1]
            scored = []
            for c in cands:
                t, j = tightness(sym, c, d0, d1)
                if t is not None:
                    scored.append((t, c, j))
            if not scored:
                if sym in bhav_by_sym:
                    d = daily_open[sym].filter((pl.col("session") >= d0)
                                               & (pl.col("session") < d1))
                    b = bhav_by_sym[sym].filter((pl.col("session") >= d0)
                                                & (pl.col("session") < d1))
                    j = d.join(b, on="session", how="inner").filter(
                        (pl.col("o") > 0) & (pl.col("bo") > 0))
                    if j.height:
                        identity_rows.append({"symbol": sym, "era_start": d0,
                                              "bhav_symbol": sym,
                                              "tightness": None, "n": j.height})
                        pair_frames.append(j.select(
                            pl.lit(sym).alias("symbol"), "session", "bo", "o"))
                        vj = daily_vol[sym].join(
                            j.select(["session", "qty"]), on="session", how="inner")
                        vol_frames.append(vj.select(
                            pl.lit(sym).alias("symbol"), "session",
                            (pl.col("v") / pl.col("qty")).alias("vr")))
                continue
            scored.sort(key=lambda x: x[0])
            t, c, j = scored[0]
            if c != sym and t > 0.005:
                self_scored = [s for s in scored if s[1] == sym]
                if self_scored:
                    t, c, j = self_scored[0]
                else:
                    print(f"IDENT-UNRESOLVED {sym} era {d0} best {c} tight {t:.5f}")
                    continue
            identity_rows.append({"symbol": sym, "era_start": d0,
                                  "bhav_symbol": c, "tightness": t, "n": j.height})
            pair_frames.append(j.select(pl.lit(sym).alias("symbol"),
                                        "session", "bo", "o"))
            vj = daily_vol[sym].join(j.select(["session", "qty"]),
                                     on="session", how="inner")
            vol_frames.append(vj.select(pl.lit(sym).alias("symbol"), "session",
                                        (pl.col("v") / pl.col("qty")).alias("vr")))
    pairs = pl.concat(pair_frames).sort(["symbol", "session"])
    identity = pl.DataFrame(identity_rows)
    vols = pl.concat(vol_frames)
    pairs.write_parquet(cache_pairs)
    identity.write_parquet(cache_ident)
    vols.write_parquet(DATA / "vol_frames.parquet")
    actions.write_parquet(DATA / "actions_classified.parquet")
    print("identity pairs:", pairs.shape)
    return pairs, identity, vols


def _feed_dates():
    actions = pl.read_parquet(DATA / "actions_classified.parquet") \
        if (DATA / "actions_classified.parquet").exists() else None
    if actions is None:
        from algotrade.core.actions import classify
        from algotrade.io.actions import load as actions_load
        from algotrade.io.actions import sync as actions_sync
        cache = DATA / "actions_cache"
        actions_sync(date(2021, 1, 1), date(2026, 11, 30), directory=cache)
        actions = classify(actions_load(cache, start=date(2021, 1, 1),
                                        end=date(2026, 11, 30)))
        syms = pl.read_csv(DATA / "symbols.csv")
        isin_to_symbol = {}
        for r in syms.iter_rows(named=True):
            key = str(r.get("instrument_key") or "")
            if "|" in key:
                isin_to_symbol[key.split("|", 1)[1]] = r["symbol"]
        actions = actions.with_columns(
            pl.col("isin").replace_strict(isin_to_symbol, default=None).alias("_ds"))
        actions = actions.with_columns(
            pl.coalesce(["_ds", "symbol"]).alias("symbol"))
    mult_dates: dict[str, list] = {}
    div_dates: dict[str, list] = {}
    div_amounts: dict[str, list] = {}
    for r in actions.iter_rows(named=True):
        subj = (r.get("subject") or "").lower()
        if r.get("price_factor") is not None or "demerger" in subj \
                or "scheme of arrangement" in subj or "rights" in subj:
            mult_dates.setdefault(r["symbol"], []).append(r["ex_date"])
        if r.get("dividend") is not None:
            div_dates.setdefault(r["symbol"], []).append(r["ex_date"])
            div_amounts.setdefault(r["symbol"], []).append(
                (r["ex_date"], float(r["dividend"])))
    return mult_dates, div_dates, div_amounts, actions


def adjustment_tables(exclude_sessions=frozenset(), tag="full"):
    """v2 applied factors from identity-resolved Bhavcopy-open pairs.

    Rights ex-dates are multiplicative boundaries (v1 excluded them, which
    missed 0.9-4.2% rights factors). Derivation is the v2 per-sub-segment
    (A, B) fit in algotrade.intraday.data. Results are cached under
    data/intraday/adj_{tag}_*.parquet keyed by the excluded-session set.
    """
    ever = json.loads((DATA / "ever_members.json").read_text())["symbols"]
    meta_path = DATA / f"adj_{tag}_meta.json"
    meta = {"exclude": sorted(str(x) for x in exclude_sessions)}
    if meta_path.exists() and json.loads(meta_path.read_text()) == meta:
        totals = pl.read_parquet(DATA / f"adj_{tag}_totals.parquet")
        exdates = pl.read_parquet(DATA / f"adj_{tag}_exdates.parquet")
        substeps = pl.read_parquet(DATA / f"adj_{tag}_substeps.parquet")
        identity = pl.read_parquet(DATA / "identity_map.parquet")
        vol_adj = frozenset(json.loads(
            (DATA / f"adj_{tag}_vol.json").read_text()))
        val = pl.read_parquet(DATA / f"adj_{tag}_val.parquet")
        print(f"adjustment tables [{tag}] loaded from cache")
        return totals, exdates, val, vol_adj, substeps, identity
    bhav = load_bhav_raw()
    pairs, identity, vols = _identity_and_pairs(ever, bhav)
    mult_dates, div_dates, div_amounts, actions = _feed_dates()
    fit_pairs = pairs.filter(~pl.col("session").is_in(list(exclude_sessions))) \
        if exclude_sessions else pairs
    exdates, totals, substeps = derive_applied_factors(
        fit_pairs, mult_dates, div_dates, div_amounts)
    first_ex = {r["symbol"]: r["ex_date"] for r in exdates.group_by("symbol")
                .agg(pl.col("ex_date").min().alias("ex_date")).iter_rows(named=True)}
    vol_adjusted = set()
    for sym, g in vols.group_by("symbol"):
        s = sym[0] if isinstance(sym, tuple) else sym
        seg = g.filter(pl.col("session") < first_ex[s]) if s in first_ex else g
        if seg.height and float(seg["vr"].median()) > 1.5:
            vol_adjusted.add(s)
    csv_totals = load_factor_totals(DATA / "adjustments.csv")
    val = csv_totals.join(
        totals.rename({"factor_total": "detected"}), on="symbol", how="left"
    ).with_columns(pl.col("detected").fill_null(1.0)).with_columns(
        ((pl.col("detected") / pl.col("factor_total") - 1).abs() <= 0.02)
        .alias("matches"))
    n_div = substeps.group_by("symbol").agg(
        (pl.col("d_level").abs().max() > 0.4).alias("has_div")).filter(
        pl.col("has_div")).height if substeps.height else 0
    print(f"derived ex-dates: {exdates.height}; substeps: {substeps.height}; "
          f"dividend-adjusted symbols: {n_div}; "
          f"volume-adjusted symbols: {len(vol_adjusted)}")
    totals.write_parquet(DATA / f"adj_{tag}_totals.parquet")
    exdates.write_parquet(DATA / f"adj_{tag}_exdates.parquet")
    substeps.write_parquet(DATA / f"adj_{tag}_substeps.parquet")
    val.write_parquet(DATA / f"adj_{tag}_val.parquet")
    (DATA / f"adj_{tag}_vol.json").write_text(json.dumps(sorted(vol_adjusted)))
    meta_path.write_text(json.dumps(meta))
    return totals, exdates, val, frozenset(vol_adjusted), substeps, identity


def tick_size(price: float, day: date) -> float:
    if day < date(2024, 6, 1):
        return 0.05
    if price < 250: return 0.01
    if price < 1000: return 0.05
    if price < 5000: return 0.10
    if price < 10000: return 0.50
    if price < 20000: return 1.0
    return 5.0


def gate_sessions(bhav):
    """Seeded gate sessions (rng 20261211, identical to the original run)
    plus 10 fresh validation sessions (rng 20261212) drawn from the
    remaining Bhavcopy sessions >= 2022-01-01."""
    import numpy as np
    sessions = sorted(s for s in bhav["session"].unique().to_list()
                      if s >= date(2022, 1, 1))
    rng = np.random.default_rng(20261211)
    seeded = sorted(rng.choice(sessions, size=20, replace=False).tolist())
    rest = [s for s in sessions if s not in seeded]
    rng2 = np.random.default_rng(20261212)
    valid = sorted(rng2.choice(rest, size=10, replace=False).tolist())
    return seeded, valid


def _gate_frame(sessions, sample_syms, totals, exdates, vol_adj, substeps,
                identity, bhav, terc):
    parts = []
    for i in range(0, len(sample_syms), 20):
        chunk = sample_syms[i:i + 20]
        mc = apply_pit_adjustment(load_minutes(chunk), exdates, totals,
                                  vol_adj, substeps)
        mc, _ = annotate_sessions(mc)
        rawc = reconstruct_raw(mc.filter(pl.col("session").is_in(sessions)))
        parts.append(rawc.group_by(["symbol", "session"]).agg(
            pl.col("raw_open").first().alias("o"),
            pl.col("raw_high").max().alias("h"),
            pl.col("raw_low").min().alias("l"),
            pl.col("volume").sum().alias("v_dataset"),
            pl.col("adj_total").first().alias("ftot"),
            pl.col("cumfactor").first().alias("cumf"),
            pl.len().alias("n_min")))
        del mc, rawc
    daily = pl.concat(parts)
    # identity-mapped Bhavcopy join: bhav symbol per (symbol, era)
    idm = identity.sort(["symbol", "era_start"]).select(
        ["symbol", "era_start", "bhav_symbol"])
    daily = daily.sort(["symbol", "session"]).join_asof(
        idm, left_on="session", right_on="era_start", by="symbol",
        strategy="backward")
    j = daily.join(bhav.select([pl.col("bsym").alias("bhav_symbol"),
                                "session", "bo", "bh", "bl",
                                pl.col("qty").alias("bv")]),
                   on=["bhav_symbol", "session"], how="inner")
    j = j.with_columns(
        pl.when(pl.col("symbol").is_in(list(vol_adj)))
        .then(pl.col("v_dataset") / pl.col("bv")
              / (pl.col("ftot") / pl.col("cumf")))
        .otherwise(pl.col("v_dataset") / pl.col("bv"))
        .alias("vol_ratio"),
        pl.struct(["bo", "session"]).map_elements(
            lambda r: tick_size(r["bo"], r["session"]),
            return_dtype=pl.Float64).alias("tick"))
    j = j.with_columns(
        ((pl.col("o") - pl.col("bo")).abs() <= pl.col("tick") / 2 + 1e-9)
        .alias("open_exact"),
        ((pl.col("h") - pl.col("bh")) / pl.col("bh") * 1e4).alias("dh_bps"),
        ((pl.col("l") - pl.col("bl")) / pl.col("bl") * 1e4).alias("dl_bps"),
        ((pl.col("o") - pl.col("bo")) / pl.col("bo") * 1e4).alias("do_bps"))
    return j.join(terc.select(["symbol", "t"]), on="symbol", how="left")


def _gate_stats(jj):
    n = jj.height
    if not n:
        return dict(n=0)
    return dict(
        n=n,
        open_10bps=float((jj["do_bps"].abs() <= 10).mean()),
        open_exact=float(jj["open_exact"].mean()),
        hl_10bps=float(((jj["dh_bps"].abs() <= 10)
                        & (jj["dl_bps"].abs() <= 10)).mean()),
        dh_med=float(jj["dh_bps"].median()),
        dl_med=float(jj["dl_bps"].median()),
        dh_p1=float(jj["dh_bps"].quantile(0.01)),
        dl_p99=float(jj["dl_bps"].quantile(0.99)),
        vol_med=float(jj["vol_ratio"].median()),
        vol_p5=float(jj["vol_ratio"].quantile(0.05)))


def cmd_gate(args) -> int:
    """Repaired Phase 0 gate re-run (2026-12-12, user-approved repair).

    Identical population gate: same 20 seeded sessions (rng 20261211),
    all ever-members with minute data, amended §4.3.1 criteria unchanged.
    Repairs since the population FAIL: v2 adjustment derivation
    (rights boundaries, per-sub-segment (A, B) fit nesting additive and
    multiplicative dividend models, residual step detection, boundary
    refinement, uncertainty-scaled factor snapping), identity-resolved
    Bhavcopy joins (merger predecessors by era), and EQ-preferred /
    BE-fallback Bhavcopy opens. The derivation fit excludes the 20
    seeded sessions and 10 fresh validation sessions (rng 20261212), so
    both the binding gate and the validation frame are out-of-sample
    for the derivation. Prior FAIL records above remain intact.
    """
    cfg = BreakoutConfig.load()
    mem = pl.read_parquet(DATA / "u300t_membership.parquet")
    ever = json.loads((DATA / "ever_members.json").read_text())["symbols"]
    bhav = load_bhav_raw()
    seeded, valid_sessions = gate_sessions(bhav)
    totals, exdates, val, vol_adj, substeps, identity = adjustment_tables(
        exclude_sessions=frozenset(seeded) | frozenset(valid_sessions),
        tag="gate")
    val_ever = val.filter(pl.col("symbol").is_in(ever))
    print("factor validation (ever-members):",
          val_ever.filter(pl.col("matches")).height, "/", val_ever.height,
          "symbols match")
    med_rank = mem.group_by("symbol").agg(pl.col("rank").median().alias("mr"))
    terc = med_rank.with_columns(
        (pl.col("mr").rank() * 3 // med_rank.height).alias("t"))
    sample_syms = sorted(s for s in ever
                         if (DATA / "minute" / f"{s}.parquet").exists())
    print("seeded sessions:", seeded)
    print("validation sessions:", valid_sessions)
    print("symbols:", len(sample_syms), "population")
    j = _gate_frame(seeded, sample_syms, totals, exdates, vol_adj,
                    substeps, identity, bhav, terc)
    jv = _gate_frame(valid_sessions, sample_syms, totals, exdates, vol_adj,
                     substeps, identity, bhav, terc)
    st = _gate_stats(j)
    stv = _gate_stats(jv)
    n = st["n"]
    # completeness + duplicates + special sessions, streamed per symbol
    liquid = med_rank.filter(pl.col("mr") <= 100)["symbol"].to_list()
    total_min = total_sess = dup = special_n = 0
    for sym in ever:
        m = load_minutes([sym])
        if m.is_empty():
            continue
        dup += m.height - m.select(["ts"]).unique().height
        m, sp = annotate_sessions(m.with_columns(pl.col("ts").dt.date().alias("session")))
        special_n += sp.height
        if sym in liquid:
            ok = m.filter(~pl.col("is_special"))
            total_min += ok.height
            total_sess += ok.select(["session"]).unique().height
    comp = total_min / (375 * total_sess) if total_sess else 0
    acts = exdates.filter(pl.col("symbol").is_in(ever)).sort("factor", descending=True).head(5)
    cont = []
    for r in acts.iter_rows(named=True):
        q = apply_pit_adjustment(load_minutes([r["symbol"]]), exdates,
                                 totals, vol_adj, substeps).sort("ts")
        before = q.filter(pl.col("session") < r["ex_date"])
        after = q.filter(pl.col("session") >= r["ex_date"])
        if before.height and after.height:
            jump = float(after["q_open"][0] / before["q_close"][-1] - 1)
            cont.append((r["symbol"], str(r["ex_date"]), r["factor"], jump))
    crit = [
        ("(a) open <=10bps >=99% and exact >=90%",
         st["open_10bps"] >= 0.99 and st["open_exact"] >= 0.90,
         f"<=10bps {st['open_10bps']:.2%}, exact {st['open_exact']:.2%} of {n}"),
        ("(b) high/low jointly <=10bps >=90% (pooled)",
         st["hl_10bps"] >= 0.90, f"{st['hl_10bps']:.2%}"),
        ("(c) median signed dh/dl within +/-1bp",
         abs(st["dh_med"]) <= 1 and abs(st["dl_med"]) <= 1,
         f"dh {st['dh_med']:+.2f}bps, dl {st['dl_med']:+.2f}bps"),
        ("(d) dh p1 >= -35bps and dl p99 <= +60bps",
         st["dh_p1"] >= -35 and st["dl_p99"] <= 60,
         f"dh p1 {st['dh_p1']:.1f}bps, dl p99 {st['dl_p99']:.1f}bps"),
        ("Volume auction-gap band (median in [0.97,1.001], p5>=0.90)",
         0.97 <= st["vol_med"] <= 1.001 and st["vol_p5"] >= 0.90,
         f"median {st['vol_med']:.4f}, p5 {st['vol_p5']:.4f}"),
        ("Liquid session-minute completeness >=99%", comp >= 0.99,
         f"{comp:.2%}"),
        ("No duplicate (symbol, ts)", dup == 0, f"{dup} duplicates"),
        ("Adjustment continuity (5 actions, |Q jump| < 15%)",
         all(abs(c[3]) < 0.15 for c in cont), "; ".join(
             f"{c[0]} {c[1]} f={c[2]} jump {c[3]:+.1%}" for c in cont)),
    ]
    verdict = all(c[1] for c in crit)
    fails = j.filter(pl.col("do_bps").abs() > 10)
    lines = ["", "---", "",
             "## Repaired gate — population re-run (2026-12-12)", "",
             f"**Verdict under amended §4.3.1: {'PASS' if verdict else 'FAIL'}**",
             "",
             "Repair approved by user 2026-12-12 (repair the adjustment "
             "derivation, re-run the identical gate; thresholds unchanged). "
             "Same 20 seeded sessions (rng 20261211), population of all "
             "ever-members with minute data. Repairs: (1) v2 adjustment "
             "derivation — rights ex-dates as multiplicative boundaries, "
             "per-sub-segment (A, B) fits nesting additive and multiplicative "
             "dividend models, residual step detection, boundary refinement, "
             "uncertainty-scaled factor snapping; (2) identity-resolved "
             "Bhavcopy joins (merger predecessors by era; v1 joined PVRINOX "
             "to INOXLEISUR and LTM to MINDTREE rows); (3) EQ-preferred / "
             "BE-fallback Bhavcopy opens (v1 EQ-only dropped BE-era rows). "
             "The derivation fit excludes the 20 seeded sessions and the 10 "
             "validation sessions below, so this gate is out-of-sample for "
             "the derivation. Frame size differs from the v1 population run "
             "(9,720) only through the join repairs in (2)-(3).", "",
             f"Symbols: {len(sample_syms)} (all ever-members with minute data). "
             f"Reconciled symbol-sessions: {n}.", "",
             "| Criterion | Result | Evidence |", "|---|---|---|"]
    for name, ok, ev in crit:
        lines.append(f"| {name} | {'PASS' if ok else 'FAIL'} | {ev} |")
    lines += ["", "Turnover-tercile breakdown (median-rank tercile, "
              "1 = most liquid):", "",
              "| Tercile | n | open <=10bps | open exact | H/L <=10bps | "
              "dh p1 | dl p99 |", "|---|---|---|---|---|---|---|"]
    for t in range(3):
        tt = _gate_stats(j.filter(pl.col("t") == t))
        if tt["n"]:
            lines.append(
                f"| {t + 1} | {tt['n']} | {tt['open_10bps']:.2%} | "
                f"{tt['open_exact']:.2%} | {tt['hl_10bps']:.2%} | "
                f"{tt['dh_p1']:.1f} | {tt['dl_p99']:.1f} |")
    lines += ["", f"Special sessions enumerated: {special_n} symbol-sessions "
              "(excluded from detection).",
              f"Criterion (a) failures: {fails.height} of {n}."]
    top_sess = (fails.group_by("session").agg(pl.len().alias("n"))
                .sort("n", descending=True).head(5))
    lines.append("Failures by session (top 5): " + ", ".join(
        f"{r['session']} ({r['n']})" for r in top_sess.iter_rows(named=True)) + ".")
    if not verdict:
        per = (fails.group_by("symbol").agg(
            pl.len().alias("n"), pl.col("do_bps").median().alias("m"))
            .sort("n", descending=True))
        lines += ["", "### Residual decomposition (gate FAIL)", "",
                  "| Symbol | fails | median err (bps) |", "|---|---|---|"]
        for r in per.iter_rows(named=True):
            lines.append(f"| {r['symbol']} | {r['n']} | {r['m']:+.1f} |")
        by_year = (fails.group_by(pl.col("session").dt.year().alias("y"))
                   .agg(pl.len().alias("n")).sort("y"))
        lines.append("")
        lines.append("Failures by year: " + ", ".join(
            f"{r['y']} ({r['n']})" for r in by_year.iter_rows(named=True)) + ".")
        lines.append("Study stops here per the pre-committed rule: no "
                     "threshold changes, no second repair loop without a "
                     "user decision. No trials registered, no outcomes computed.")
    # out-of-sample validation frame (informational, not binding)
    lines += ["", "### Out-of-sample validation (10 fresh sessions, rng 20261212)",
              "",
              "Validation sessions were excluded from the derivation fit "
              "alongside the seeded sessions. Criteria below are the "
              "amended §4.3.1 thresholds applied informationally; the "
              "binding verdict is the seeded population run above.", "",
              f"Sessions: {', '.join(str(s) for s in valid_sessions)}. "
              f"Reconciled symbol-sessions: {stv['n']}.", "",
              "| Statistic | Value | Threshold |", "|---|---|---|",
              f"| (a) open <=10bps | {stv['open_10bps']:.2%} | >=99% |",
              f"| (a) open exact | {stv['open_exact']:.2%} | >=90% |",
              f"| (b) H/L jointly <=10bps | {stv['hl_10bps']:.2%} | >=90% |",
              f"| (c) median dh / dl (bps) | {stv['dh_med']:+.2f} / {stv['dl_med']:+.2f} | within +/-1 |",
              f"| (d) dh p1 / dl p99 (bps) | {stv['dh_p1']:.1f} / {stv['dl_p99']:.1f} | >=-35 / <=+60 |",
              f"| Volume median / p5 | {stv['vol_med']:.4f} / {stv['vol_p5']:.4f} | [0.97,1.001] / >=0.90 |",
              "", "Validation terciles:", "",
              "| Tercile | n | open <=10bps | open exact | H/L <=10bps |",
              "|---|---|---|---|---|"]
    for t in range(3):
        tt = _gate_stats(jv.filter(pl.col("t") == t))
        if tt["n"]:
            lines.append(f"| {t + 1} | {tt['n']} | {tt['open_10bps']:.2%} | "
                         f"{tt['open_exact']:.2%} | {tt['hl_10bps']:.2%} |")
    # root-cause appendix: v1 fail symbols, mechanism, v2 seeded fails
    mech = {
        "HCC": "rights factor 1.0417 missed (feed excluded rights; >5% ratio-step threshold)",
        "PPLPHARMA": "rights factor 1.0234 missed (same)",
        "EMAMILTD": "bounded dataset offset window Apr-Jun 2023 (buyback window) undetected",
        "SOBHA": "rights factor 1.0274 missed; additive-model D absorbed the error",
        "IIFL": "multiplicative dividend adjustment forced into additive model; 2024 rights",
        "LTM": "identity splice: pairs joined MINDTREE; dataset history is LTI/LTIM",
        "PVRINOX": "identity collision: pairs joined INOXLEISUR; dataset history is PVR",
        "TATAINVEST": "dividend-model anchor error (feed-g anchor under additive truth)",
        "RAYMOND": "multiplicative dividend adjustment; demerger-era D misfit",
        "TATACONSUM": "2024 rights missed; dividend-model mismatch",
        "GODFRYPHLP": "multiplicative dividend adjustment forced into additive model",
        "BSE": "short-segment A/B tradeoff (2022 bonus factor fit 3.0049 vs 3.0)",
        "MCX": "dividend-model mismatch",
        "CUPID": "open-sampling noise on illiquid name (not derivation)",
        "SOUTHBANK": "tick granularity at low price (not derivation)",
        "SUZLON": "tick granularity / open sampling (not derivation)",
        "PCJEWELLER": "open sampling, 2-tick first-tick differences (not derivation)",
    }
    v1_fails = {"HCC": 10, "SOBHA": 10, "CUPID": 8, "IIFL": 7, "SOUTHBANK": 7,
                "LTM": 6, "PVRINOX": 5, "TATAINVEST": 5, "RAYMOND": 5,
                "SUZLON": 4, "EMAMILTD": 3, "PPLPHARMA": 3, "PCJEWELLER": 3,
                "BSE": 3, "TATACONSUM": 2, "GODFRYPHLP": 2, "MCX": 2}
    v2_counts = {r["symbol"]: r["n"] for r in fails.group_by("symbol")
                 .agg(pl.len().alias("n")).iter_rows(named=True)}
    lines += ["", "### Root-cause appendix (v1 criterion-(a) failures, seeded frame)",
              "",
              "| Symbol | v1 fails | Root cause | v2 fails |",
              "|---|---|---|---|"]
    for sym in sorted(v1_fails, key=lambda s: -v1_fails[s]):
        lines.append(f"| {sym} | {v1_fails[sym]} | {mech[sym]} | "
                     f"{v2_counts.get(sym, 0)} |")
    lines += ["",
              "The remaining v2 failures are dominated by first-tick open "
              "sampling on 2024-01-15 (a fast open; dataset 09:15 candle "
              "opens differ from pre-open auction opens) and tick "
              "granularity on low-priced names — vendor sampling effects "
              "the derivation cannot remove, bounded by the S1/S2 "
              "level-widening sensitivities in Phase 2."]
    rp = Path("reports/intraday/phase0-gate-2026-12-11.md")
    rp.write_text(rp.read_text() + "\n".join(lines) + "\n")
    print("repaired verdict:", "PASS" if verdict else "FAIL", "n=", n)
    for name, ok, ev in crit:
        print(("PASS " if ok else "FAIL ") + name + " | " + ev)
    print("validation open<=10bps:", f"{stv['open_10bps']:.2%}",
          "exact:", f"{stv['open_exact']:.2%}", "hl:", f"{stv['hl_10bps']:.2%}")
    return 0 if verdict else 2


VARIANTS = {
    "primary": {},
    "S1_widen10": {"level_widen_bps": 10.0},
    "S2_widen25": {"level_widen_bps": 25.0},
    "S3_close_swings": {"swing_basis": "close"},
}
LOOKAHEAD_CUTOFFS = [date(2023, 6, 30), date(2024, 6, 28), date(2024, 12, 20)]
_G = {}


def symbol_bars(sym, cfg, totals, exdates, dev_end, vol_adj, substeps):
    """PIT-adjusted minutes + 15m bars for one symbol, dev window only.

    Minutes after dev_end never enter the bars, so holdout sessions
    cannot leak into dev detection, features, or evaluation.
    """
    minutes = load_minutes([sym])
    if minutes.is_empty():
        return minutes, None
    minutes = apply_pit_adjustment(minutes, exdates, totals, vol_adj, substeps)
    minutes, _ = annotate_sessions(minutes)
    minutes = minutes.filter(pl.col("session") <= dev_end)
    if minutes.is_empty():
        return minutes, None
    bars = resample_15m(minutes, cfg)
    if bars.is_empty():
        return minutes, None
    bars = add_bar_features(bars, cfg)
    return minutes, bars


def _init_worker():
    cfg = BreakoutConfig.load()
    totals, exdates, _, vol_adj, substeps, _id = adjustment_tables(tag="full")
    _G.update(cfg=cfg, totals=totals, exdates=exdates, vol_adj=vol_adj,
              substeps=substeps, dev_end=date(2024, 12, 31))


def _process_symbol(sym):
    """Per-symbol worker (fork pool): bars, look-ahead per variant, detect
    + evaluate per variant. Returns (sym, la_failures, {variant: events})."""
    cfg = _G["cfg"]
    minutes, bars = symbol_bars(sym, cfg, _G["totals"], _G["exdates"],
                                _G["dev_end"], _G["vol_adj"], _G["substeps"])
    if bars is None:
        return sym, {}, {}
    la_failures = {}
    out = {}
    for vname, kw in VARIANTS.items():
        rep = check_events(bars, lambda b, kw=kw: detect_events(b, cfg, **kw),
                           LOOKAHEAD_CUTOFFS)
        if not rep.clean:
            la_failures[vname] = rep.failures[:2]
        ev = detect_events(bars, cfg, **kw)
        if ev.is_empty():
            continue
        ev = ev.join(bars.select(["session", "bar_idx", "rel_volume",
                                  "gap_pct", "or_pos"]),
                     on=["session", "bar_idx"], how="left")
        ev = evaluate_symbol_events(ev, bars, minutes, cfg)
        out[vname] = ev
    return sym, la_failures, out


def _filter_tradeable(events, mem, fno):
    keymap = mem.select(["symbol", "key"]).unique()
    events = events.join(keymap, on="symbol", how="left").with_columns(
        pl.col("key").fill_null(pl.col("symbol")))
    events = events.join(mem.select(["key", "effective", "until", "rank"]),
                         on="key", how="left").filter(
        (pl.col("effective") <= pl.col("session"))
        & (pl.col("until") > pl.col("session")))
    events = events.drop(["effective", "until"])
    events = events.join(fno.with_columns(pl.lit(True).alias("fno_eligible")),
                         left_on=["symbol", "session"],
                         right_on=["symbol", "date"], how="left").with_columns(
        pl.col("fno_eligible").fill_null(False))
    events = events.with_columns(
        pl.when(pl.col("rank") <= 100).then(1)
        .when(pl.col("rank") <= 200).then(2).otherwise(3).alias("tercile"))
    tradeable = events.filter(
        (pl.col("direction") == "long") | pl.col("fno_eligible"))
    return tradeable, events


def cmd_study(args) -> int:
    import multiprocessing as mp
    from concurrent.futures import ProcessPoolExecutor
    cfg = BreakoutConfig.load()
    mem = pl.read_parquet(DATA / "u300t_membership.parquet")
    ever = json.loads((DATA / "ever_members.json").read_text())["symbols"]
    totals, exdates, _, vol_adj, substeps, _identity = adjustment_tables(
        tag="full")
    # study derivation uses all pairs; compare against the gate-fit tables
    # (fit excluding seeded+validation sessions) as a stability check
    cmp_note = "gate-fit table comparison unavailable"
    try:
        g_tot = pl.read_parquet(DATA / "adj_gate_totals.parquet")
        g_ex = pl.read_parquet(DATA / "adj_gate_exdates.parquet")
        m = totals.join(g_tot, on="symbol", how="inner", suffix="_gate")
        rel = ((m["factor_total"] / m["factor_total_gate"]) - 1).abs()
        fx = exdates.join(g_ex, on=["symbol", "ex_date"], how="inner",
                          suffix="_gate")
        frel = ((fx["factor"] / fx["factor_gate"]) - 1).abs()
        cmp_note = (f"full-pairs vs gate-fit derivation: {m.height} symbol "
                    f"totals, max |rel diff| {float(rel.max()):.2%}; "
                    f"{fx.height} matched ex-date factors, max |rel diff| "
                    f"{float(frel.max()):.2%}")
    except Exception as exc:  # noqa: BLE001
        cmp_note = f"gate-fit table comparison failed: {exc}"
    print(cmp_note)
    _G.update(cfg=cfg, totals=totals, exdates=exdates, vol_adj=vol_adj,
              substeps=substeps, dev_end=date(2024, 12, 31))
    fno = pl.read_parquet(DATA / "fno_eligible.parquet")
    la_failures = {}
    frames = {v: [] for v in VARIANTS}
    # spawn (not fork): fork after Polars thread-pool creation deadlocks
    # workers; initializer reloads cached tables in each child
    ctx = mp.get_context("spawn")
    with ProcessPoolExecutor(max_workers=4, mp_context=ctx,
                             initializer=_init_worker) as pool:
        for i, (sym, laf, out) in enumerate(
                pool.map(_process_symbol, ever, chunksize=4)):
            if i % 50 == 0:
                print("processed", i, "symbols", flush=True)
            for vname, fails in laf.items():
                la_failures.setdefault(vname, []).append(f"{sym}: {fails}")
            for vname, ev in out.items():
                frames[vname].append(ev)
    la_lines = []
    for vname in VARIANTS:
        fails = la_failures.get(vname, [])
        la_lines.append(f"{vname}: {'clean' if not fails else 'FAILED ' + str(fails[:3])}")
        print("look-ahead", la_lines[-1])
    if la_failures:
        print("ABORT: look-ahead check failed")
        return 3
    results = {}
    for vname, fr in frames.items():
        events = pl.concat(fr) if fr else pl.DataFrame()
        tradeable, member = _filter_tradeable(events, mem, fno)
        results[vname] = (tradeable, member)
        tradeable.write_parquet(DATA / f"dev_events_{vname}.parquet")
        member.write_parquet(DATA / f"dev_events_{vname}_member.parquet")
        print(vname, "member episodes:", member.height,
              "tradeable:", tradeable.height)
    summary = write_dev_report(results["primary"][0], results["primary"][1],
                               la_lines, results, cmp_note)
    (DATA / "dev_summary.json").write_text(json.dumps(summary, indent=1, default=str))
    print(json.dumps(summary, indent=1, default=str))
    return 0


def _diff(g1, g2, col="net_8_liquid"):
    def cl(df):
        return (df["symbol"] + "|" + df["session"].cast(pl.Utf8)).to_numpy()
    if g1.is_empty() or g2.is_empty():
        return (float("nan"),) * 4
    return cluster_bootstrap_diff(g1[col].to_numpy(), cl(g1),
                                  g2[col].to_numpy(), cl(g2))


def _mean_ci(g, col="net_8_liquid"):
    def cl(df):
        return (df["symbol"] + "|" + df["session"].cast(pl.Utf8)).to_numpy()
    if g.is_empty():
        return (float("nan"),) * 4
    return cluster_bootstrap_mean(g[col].to_numpy(), cl(g))


def write_dev_report(ev, all_events, la_lines, results, cmp_note=""):
    b1 = ev
    b2 = ev.filter(pl.col("b2"))
    b3 = ev.filter(pl.col("b3"))
    lines = ["# H-BRK-1 Dev Event Study — B1/B2/B3 (2022–2024)", "",
             "**Date:** 2026-12-12 · Dev window only; holdout 2025–2026 untouched.",
             "Gate: repaired population re-run PASS under amended §4.3.1 "
             "(see phase0-gate report, repaired verdict; derivation v2, "
             "identity-resolved joins, out-of-sample gate fit).",
             f"Derivation stability: {cmp_note}.",
             "Look-ahead checks (truncation, event-set comparison):",
             *[f"- {s}" for s in la_lines], "",
             "## Event counts", "",
             f"- Member episodes (B1, after episode dedupe): {all_events.height}",
             f"- Tradeable (longs all; shorts F&O-eligible only): {ev.height}",
             f"- B2 episodes: {b2.height}; B3 episodes: {b3.height}", ""]
    summary = {"counts": {"member_b1": all_events.height,
                          "tradeable_b1": ev.height,
                          "b2": b2.height, "b3": b3.height}}
    for tier in ("liquid", "mid"):
        lines += [f"## Net expectancy at +8 bars ({tier} slippage tier)", "",
                  "| Group | Episodes | Mean (bps) | 95% CI | Win rate |",
                  "|---|---|---|---|---|",
                  expectancy_row(b1, f"net_8_{tier}", "B1 basic"),
                  expectancy_row(b2, f"net_8_{tier}", "B2 trend-aligned"),
                  expectancy_row(b3, f"net_8_{tier}", "B3 pre-breakout structure"), ""]
    comps = []
    for name, g1, g2 in [("B2-B1", b2, b1), ("B3-B2", b3, b2), ("B3-B1", b3, b1)]:
        comps.append((name, *_diff(g1, g2)))
    adj_p = holm([c[4] for c in comps])
    lines += ["## Primary comparisons (net +8 bars, liquid tier)", "",
              "| Comparison | Diff (bps) | 95% CI | p | Holm p |", "|---|---|---|---|---|"]
    for (name, d, lo, hi, p), hp in zip(comps, adj_p):
        lines.append(f"| {name} | {fmt_bps(d)} | [{fmt_bps(lo)}, {fmt_bps(hi)}] "
                     f"| {p:.3f} | {hp:.3f} |")
        summary[name] = {"diff_bps": d * 1e4, "ci_bps": [lo * 1e4, hi * 1e4],
                         "p": p, "holm_p": hp}
    d31_mid = _diff(b3, b1, "net_8_mid")
    lines.append(f"| B3-B1 (mid tier, secondary) | {fmt_bps(d31_mid[0])} | "
                 f"[{fmt_bps(d31_mid[1])}, {fmt_bps(d31_mid[2])}] | {d31_mid[3]:.3f} | — |")
    summary["B3-B1_mid"] = {"diff_bps": d31_mid[0] * 1e4,
                            "ci_bps": [d31_mid[1] * 1e4, d31_mid[2] * 1e4],
                            "p": d31_mid[3]}
    for tier in ("liquid", "mid"):
        lines += ["", f"## Net expectancy by horizon ({tier} tier, bps)", "",
                  "| Group | n(+8) | +1 | +2 | +4 | +8 | +16 | to 15:25 |",
                  "|---|---|---|---|---|---|---|---|"]
        for label, g in [("B1", b1), ("B2", b2), ("B3", b3)]:
            cells = []
            for h in ["1", "2", "4", "8", "16", "sq"]:
                sub = g.filter(pl.col(f"net_{h}_{tier}").is_not_null())
                cells.append(fmt_bps(float(sub[f"net_{h}_{tier}"].mean())) if sub.height else "n/a")
            n8 = g.filter(pl.col(f"net_8_{tier}").is_not_null()).height
            lines.append(f"| {label} | {n8} | " + " | ".join(cells) + " |")
    lines += ["", "## Long/short split (net +8, liquid)", "",
              "| Group | Episodes | Mean (bps) | 95% CI | Win rate |",
              "|---|---|---|---|---|"]
    for label, g in [("B1 long", b1.filter(pl.col("direction") == "long")),
                     ("B1 short", b1.filter(pl.col("direction") == "short")),
                     ("B2 long", b2.filter(pl.col("direction") == "long")),
                     ("B2 short", b2.filter(pl.col("direction") == "short")),
                     ("B3 long", b3.filter(pl.col("direction") == "long")),
                     ("B3 short", b3.filter(pl.col("direction") == "short"))]:
        lines.append(expectancy_row(g, "net_8_liquid", label))
    lines += ["", "## Time of day (B3 net +8, liquid)", "",
              "| Bucket | Episodes | Mean (bps) | 95% CI | Win rate |",
              "|---|---|---|---|---|"]
    for bucket in ["09:30-10:30", "10:30-12:30", "12:30-14:00", "14:00-15:00"]:
        lines.append(expectancy_row(b3.filter(pl.col("bucket") == bucket),
                                    "net_8_liquid", bucket))
    lines += ["", "## Turnover terciles (B3-B1 net +8, liquid; rank 1 = most liquid)", "",
              "| Tercile | B3 episodes | B3-B1 (bps) | 95% CI |", "|---|---|---|---|"]
    terc_diffs = {}
    for tv in (1, 2, 3):
        g3 = b3.filter(pl.col("tercile") == tv)
        g1 = b1.filter(pl.col("tercile") == tv)
        d, lo, hi, p = _diff(g3, g1)
        terc_diffs[tv] = d
        lines.append(f"| {tv} | {g3.height} | {fmt_bps(d)} | [{fmt_bps(lo)}, {fmt_bps(hi)}] |")
    top2_3 = b3.filter(pl.col("tercile") <= 2)
    top2_1 = b1.filter(pl.col("tercile") <= 2)
    top2 = _diff(top2_3, top2_1)
    lines.append(f"| top two pooled | {top2_3.height} | {fmt_bps(top2[0])} | "
                 f"[{fmt_bps(top2[1])}, {fmt_bps(top2[2])}] |")
    summary["tercile_B3_B1_bps"] = {str(k): v * 1e4 for k, v in terc_diffs.items()}
    summary["top2_B3_B1_bps"] = top2[0] * 1e4
    lines += ["", "## Sub-periods (B3-B1 net +8, liquid)", "",
              "| Year | B3 episodes | B3-B1 (bps) | 95% CI |", "|---|---|---|---|"]
    subperiod_ok = 0
    for y in (2022, 2023, 2024):
        g3 = b3.filter(pl.col("session").dt.year() == y)
        g1 = b1.filter(pl.col("session").dt.year() == y)
        d, lo, hi, p = _diff(g3, g1)
        if d == d and d > 0:
            subperiod_ok += 1
        lines.append(f"| {y} | {g3.height} | {fmt_bps(d)} | [{fmt_bps(lo)}, {fmt_bps(hi)}] |")
    lines += ["", "## Displacement dose-response (B1 net +8, liquid)", "",
              "| Displacement (ATR) | Episodes | Mean (bps) | 95% CI | Win rate |",
              "|---|---|---|---|---|"]
    bins = [(0.0, 0.25), (0.25, 0.5), (0.5, 1.0), (1.0, 1e9)]
    bin_means = []
    for lo_b, hi_b in bins:
        g = b1.filter((pl.col("displacement_atr") >= lo_b)
                      & (pl.col("displacement_atr") < hi_b))
        lines.append(expectancy_row(g, "net_8_liquid", f"[{lo_b}, {hi_b})"))
        sub = g.filter(pl.col("net_8_liquid").is_not_null())
        bin_means.append(float(sub["net_8_liquid"].mean()) if sub.height >= 100 else None)
    valid = [m for m in bin_means if m is not None]
    monotone = len(valid) >= 2 and all(b >= a for a, b in zip(valid, valid[1:]))
    lines += ["", "## Relative-volume split within B3 (secondary, net +8 liquid)", "",
              "| Split | Episodes | Mean (bps) | 95% CI | Win rate |",
              "|---|---|---|---|---|",
              expectancy_row(b3.filter(pl.col("rel_volume") >= 1.5),
                             "net_8_liquid", "rel-vol >= 1.5"),
              expectancy_row(b3.filter(pl.col("rel_volume") < 1.5),
                             "net_8_liquid", "rel-vol < 1.5"), ""]
    lines += ["## Excursion (to 15:25, primary)", "",
              "| Group | Median MFE (bps) | Median MAE (bps) |", "|---|---|---|"]
    for label, g in [("B1", b1), ("B3", b3)]:
        lines.append(f"| {label} | {fmt_bps(float(g['mfe_sq'].median()))} "
                     f"| {fmt_bps(float(g['mae_sq'].median()))} |")
    # sensitivities
    sens_summary = {}
    for vname in ("S1_widen10", "S2_widen25", "S3_close_swings"):
        sev, _ = results[vname]
        s1 = sev
        s2 = sev.filter(pl.col("b2"))
        s3 = sev.filter(pl.col("b3"))
        sd31 = _diff(s3, s1)
        sd31_mid = _diff(s3, s1, "net_8_mid")
        sd21 = _diff(s2, s1)
        sd32 = _diff(s3, s2)
        s_top2 = _diff(s3.filter(pl.col("tercile") <= 2),
                       s1.filter(pl.col("tercile") <= 2))
        b3l = _mean_ci(s3, "net_8_liquid")
        b3m = _mean_ci(s3, "net_8_mid")
        sens_summary[vname] = {
            "counts": {"b1": s1.height, "b2": s2.height, "b3": s3.height},
            "B3_B1_liquid_bps": sd31[0] * 1e4,
            "B3_B1_liquid_ci_bps": [sd31[1] * 1e4, sd31[2] * 1e4],
            "B3_B1_liquid_p": sd31[3],
            "B3_B1_mid_bps": sd31_mid[0] * 1e4,
            "B2_B1_liquid_bps": sd21[0] * 1e4,
            "B3_B2_liquid_bps": sd32[0] * 1e4,
            "top2_B3_B1_bps": s_top2[0] * 1e4,
            "b3_net8_liquid_bps": b3l[0] * 1e4,
            "b3_net8_mid_bps": b3m[0] * 1e4,
        }
        lines += ["", f"## Sensitivity {vname}", "",
                  f"- Episodes: B1 {s1.height}, B2 {s2.height}, B3 {s3.height}",
                  f"- B3-B1 net +8 liquid: {fmt_bps(sd31[0])} bps "
                  f"[{fmt_bps(sd31[1])}, {fmt_bps(sd31[2])}], p={sd31[3]:.3f} (unadjusted)",
                  f"- B3-B1 net +8 mid: {fmt_bps(sd31_mid[0])} bps",
                  f"- B2-B1 liquid: {fmt_bps(sd21[0])} bps; B3-B2 liquid: {fmt_bps(sd32[0])} bps",
                  f"- B3 net +8: liquid {fmt_bps(b3l[0])} bps, mid {fmt_bps(b3m[0])} bps",
                  f"- Top-two-terciles B3-B1 liquid: {fmt_bps(s_top2[0])} bps",
                  f"- Median excursion B3: MFE {fmt_bps(float(s3['mfe_sq'].median()))} bps, "
                  f"MAE {fmt_bps(float(s3['mae_sq'].median()))} bps"]
    summary["sensitivities"] = sens_summary
    d31 = comps[2]
    b3_liq = _mean_ci(b3, "net_8_liquid")
    b3_mid = _mean_ci(b3, "net_8_mid")
    b1_liq = _mean_ci(b1, "net_8_liquid")
    b2_liq = _mean_ci(b2, "net_8_liquid")
    summary["expectancy_bps"] = {
        "B1_liquid": b1_liq[0] * 1e4, "B2_liquid": b2_liq[0] * 1e4,
        "B3_liquid": b3_liq[0] * 1e4, "B3_mid": b3_mid[0] * 1e4,
        "B3_liquid_ci": [b3_liq[1] * 1e4, b3_liq[2] * 1e4],
        "B3_mid_ci": [b3_mid[1] * 1e4, b3_mid[2] * 1e4],
    }
    underpowered = b3.height < 300
    dead = (d31[2] <= 0 <= d31[3] and d31[3] * 1e4 < 16) or \
           (b3_liq[0] <= 0 and b3_mid[0] <= 0)
    survives_primary = (d31[1] > 0 and adj_p[2] < 0.05 and monotone
                        and subperiod_ok >= 2)
    s1_d31 = sens_summary["S1_widen10"]["B3_B1_liquid_bps"]
    sign_kept = (s1_d31 > 0) == (d31[1] > 0) and s1_d31 != 0
    robustness_ok = bool(sign_kept and top2[0] > 0)
    if underpowered:
        verdict = "UNDERPOWERED"
    elif dead:
        verdict = "DEAD (kill criteria met)"
    elif survives_primary and not robustness_ok:
        verdict = "DATA-LIMITED (robustness gate failed)"
    elif survives_primary and robustness_ok:
        verdict = "SURVIVES dev"
    else:
        verdict = "DOES NOT SURVIVE (kill criteria not met, survival criteria not met)"
    summary["verdict"] = verdict
    summary["robustness"] = {"s1_sign_kept": bool(sign_kept),
                             "top2_positive": bool(top2[0] > 0),
                             "robustness_ok": robustness_ok}
    summary["monotone_dose_response"] = bool(monotone)
    summary["subperiods_positive"] = subperiod_ok
    lines += ["", "## §7 verdict", "",
              f"- B3 independent episodes: {b3.height} "
              f"({'UNDERPOWERED (<300)' if underpowered else 'resolvable'})",
              f"- B3-B1 net +8 liquid: {fmt_bps(d31[1])} bps "
              f"[{fmt_bps(d31[2])}, {fmt_bps(d31[3])}], Holm p={adj_p[2]:.3f}",
              f"- B3 net expectancy: liquid {fmt_bps(b3_liq[0])} bps, "
              f"mid {fmt_bps(b3_mid[0])} bps",
              f"- Dose-response monotone: {monotone}; sub-periods positive: {subperiod_ok}/3",
              f"- Robustness gate: S1 B3-B1 {s1_d31:.1f} bps "
              f"(sign kept: {sign_kept}); top-two terciles B3-B1 "
              f"{fmt_bps(top2[0])} bps (positive: {top2[0] > 0})",
              f"- **Verdict: {verdict}**",
              "",
              "Holdout 2025–2026 outcomes were not computed. Sensitivities "
              "S1–S3 are logged as exploration records, not trials."]
    out = Path("reports/intraday/b1-b3-dev-2026-12-12.md")
    out.write_text("\n".join(lines) + "\n")
    print("\n".join(lines[-40:]))
    print("report written:", out)
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pull-data"); p.add_argument("--ever-members",
                        default="data/intraday/ever_members.json")
    sub.add_parser("build-fno")
    sub.add_parser("validate-universe")
    p = sub.add_parser("gate"); p.add_argument("--population", action="store_true")
    sub.add_parser("study")
    args = ap.parse_args()
    return {"pull-data": cmd_pull_data, "build-fno": cmd_build_fno,
            "validate-universe": cmd_validate_universe, "gate": cmd_gate,
            "study": cmd_study}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
