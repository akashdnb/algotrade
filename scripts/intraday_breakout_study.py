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
from algotrade.intraday.data import (apply_pit_adjustment, derive_exdates,
                                     load_factor_totals, reconstruct_raw,
                                     validate_factors)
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
    url = f"{HF}/datasets/{dataset}/resolve/main/{path}"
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
    legacy = (f"https://archives.nseindia.com/content/historical/DERIVATIVES/"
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
            df = pl.read_csv(io.BytesIO(z.read(name)), infer_schema_length=2000)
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
    if not mc.exists():
        import subprocess
        subprocess.check_call(["git", "clone", "--quiet",
                               "https://github.com/marketcalls/india-index-pit-universe",
                               str(mc)])
    snaps = sorted(mc.rglob("*nifty500*")) + sorted(mc.rglob("*Nifty500*"))
    print("marketcalls nifty500 artefacts:", [str(s)[:80] for s in snaps[:10]])
    # membership spells if present
    spells = [s for s in mc.rglob("*.parquet") if "500" in s.name] + \
             [s for s in mc.rglob("*.csv") if "500" in s.name]
    print("candidate spell files:", [str(s) for s in spells[:10]])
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
    return pl.concat(frames).sort(["symbol", "ts"])


def load_bhav_for_exdates() -> pl.DataFrame:
    mem = pl.read_parquet(DATA / "u300t_membership.parquet")
    rename = dict(zip(mem["symbol_at_review"].to_list(), mem["symbol"].to_list()))
    rename = dict(zip(mem["symbol_at_review"].to_list(), mem["symbol"].to_list()))
    bhav = pl.read_parquet(DATA / "bhav_raw.parquet").with_columns(
        pl.col("date").cast(pl.Date).alias("session"),
        pl.col("SYMBOL").str.strip_chars().replace(rename).alias("symbol"),
        pl.col("CLOSE_PRICE").cast(pl.Float64).alias("close"),
        pl.col("PREV_CLOSE").cast(pl.Float64).alias("prev_close"),
        pl.col("SERIES").str.strip_chars().alias("series"))
    bhav = bhav.filter(pl.col("series") == "EQ").with_columns(
        pl.col("symbol").replace(rename))
    return bhav.select(["symbol", "session", "close", "prev_close"])


def adjustment_tables():
    totals = load_factor_totals(DATA / "adjustments.csv")
    exdates = derive_exdates(load_bhav_for_exdates(), totals)
    val = validate_factors(exdates, totals)
    return totals, exdates, val


def tick_size(price: float, day: date) -> float:
    if day < date(2024, 6, 1):
        return 0.05
    if price < 250: return 0.01
    if price < 1000: return 0.05
    if price < 5000: return 0.10
    if price < 10000: return 0.50
    if price < 20000: return 1.0
    return 5.0


def cmd_gate(args) -> int:
    import numpy as np
    cfg = BreakoutConfig.load()
    mem = pl.read_parquet(DATA / "u300t_membership.parquet")
    ever = json.loads((DATA / "ever_members.json").read_text())["symbols"]
    totals, exdates, val = adjustment_tables()
    print("factor validation:", val.filter(pl.col("matches")).height,
          "/", val.height, "symbols match")
    print("mismatches:", val.filter(~pl.col("matches")).to_dicts())
    # seeded sessions from the Bhavcopy session calendar (2022-2026)
    rng = np.random.default_rng(20261211)
    bhav_sessions = sorted(load_bhav_for_exdates()["session"].unique().to_list())
    bhav_sessions = [s for s in bhav_sessions if s >= date(2022, 1, 1)]
    seeded = sorted(rng.choice(bhav_sessions, size=20, replace=False).tolist())
    # stratified symbols by median rank
    med_rank = mem.group_by("symbol").agg(pl.col("rank").median().alias("mr"))
    terc = med_rank.with_columns(
        (pl.col("mr").rank() * 3 // med_rank.height).alias("t"))
    sample_syms = []
    for t in range(3):
        pool = terc.filter(pl.col("t") == t)["symbol"].to_list()
        sample_syms += sorted(rng.choice(pool, size=min(20, len(pool)),
                                         replace=False).tolist())
    print("seeded sessions:", seeded)
    print("sample symbols:", len(sample_syms))
    sample_minutes = apply_pit_adjustment(load_minutes(sample_syms), exdates, totals)
    sample_minutes, _ = annotate_sessions(sample_minutes)
    raw = reconstruct_raw(sample_minutes.filter(pl.col("session").is_in(seeded)))
    daily = (raw.group_by(["symbol", "session"]).agg(
        pl.col("raw_open").first().alias("o"), pl.col("raw_high").max().alias("h"),
        pl.col("raw_low").min().alias("l"),
        pl.col("volume").sum().alias("v_dataset"),
        pl.col("adj_total").first().alias("ftot"),
        pl.len().alias("n_min")))
    bhav = pl.read_parquet(DATA / "bhav_raw.parquet").with_columns(
        pl.col("date").cast(pl.Date).alias("session"),
        pl.col("SYMBOL").str.strip_chars().replace(rename).alias("symbol"),
        pl.col("OPEN_PRICE").cast(pl.Float64).alias("bo"),
        pl.col("HIGH_PRICE").cast(pl.Float64).alias("bh"),
        pl.col("LOW_PRICE").cast(pl.Float64).alias("bl"),
        pl.col("TTL_TRD_QNTY").cast(pl.Float64).alias("bv"))
    j = daily.join(bhav.select(["symbol", "session", "bo", "bh", "bl", "bv"]),
                   on=["symbol", "session"], how="inner")
    # volume basis auto-detect: dataset volume may be raw or factor-adjusted;
    # choose per symbol the basis whose median ratio to Bhavcopy qty is ~1
    j = j.with_columns(
        (pl.col("v_dataset") / pl.col("bv")).alias("vr_raw"),
        (pl.col("v_dataset") / pl.col("ftot") / pl.col("bv")).alias("vr_adj"))
    med = j.group_by("symbol").agg(
        pl.col("vr_raw").median().alias("m_raw"),
        pl.col("vr_adj").median().alias("m_adj"))
    med = med.with_columns(
        ((pl.col("m_raw") - 1).abs() <= (pl.col("m_adj") - 1).abs())
        .alias("vol_is_raw"))
    j = j.join(med.select(["symbol", "vol_is_raw"]), on="symbol", how="left")
    j = j.with_columns(
        pl.when(pl.col("vol_is_raw")).then(pl.col("vr_raw"))
        .otherwise(pl.col("vr_adj")).alias("vol_ratio"),
        (pl.col("o") == pl.col("bo")).alias("open_exact"),
        pl.struct(["bo", "session"]).map_elements(
            lambda r: tick_size(r["bo"], r["session"]), return_dtype=pl.Float64).alias("tick"))
    j = j.with_columns(
        ((pl.col("h") - pl.col("bh")).abs() <= pl.col("tick") + 1e-9).alias("h_ok"),
        ((pl.col("l") - pl.col("bl")).abs() <= pl.col("tick") + 1e-9).alias("l_ok"))
    n = j.height
    open_pct = float(j["open_exact"].mean()) if n else 0
    hl_pct = float((j["h_ok"] & j["l_ok"]).mean()) if n else 0
    vol_med = float(j["vol_ratio"].median()) if n else 0
    vol_p5 = float(j["vol_ratio"].quantile(0.05)) if n else 0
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
    # adjustment continuity: 5 largest-factor actions among ever-members
    acts = exdates.filter(pl.col("symbol").is_in(ever)).sort("factor", descending=True).head(5)
    cont = []
    for r in acts.iter_rows(named=True):
        q = apply_pit_adjustment(load_minutes([r["symbol"]]), exdates, totals).sort("ts")
        before = q.filter(pl.col("session") < r["ex_date"])
        after = q.filter(pl.col("session") >= r["ex_date"])
        if before.height and after.height:
            jump = float(after["q_open"][0] / before["q_close"][-1] - 1)
            cont.append((r["symbol"], str(r["ex_date"]), r["factor"], jump))
    crit = [
        ("Open exact >=99%", open_pct >= 0.99, f"{open_pct:.2%} of {n} symbol-sessions"),
        ("High/low within 1 tick >=99%", hl_pct >= 0.99, f"{hl_pct:.2%}"),
        ("Volume auction-gap band (median in [0.97,1.001], p5>=0.90)",
         0.97 <= vol_med <= 1.001 and vol_p5 >= 0.90,
         f"median {vol_med:.4f}, p5 {vol_p5:.4f}"),
        ("Liquid session-minute completeness >=99%", comp >= 0.99, f"{comp:.2%}"),
        ("No duplicate (symbol, ts)", dup == 0, f"{dup} duplicates"),
        ("Adjustment continuity (5 actions, |Q jump| < 15%)",
         all(abs(c[3]) < 0.15 for c in cont), "; ".join(
             f"{c[0]} {c[1]} f={c[2]} jump {c[3]:+.1%}" for c in cont)),
    ]
    verdict = all(c[1] for c in crit)
    lines = ["# Phase 0 Gate — §4.3 Reconciliation (H-BRK-1)", "",
             f"**Date:** 2026-12-11 · **Verdict: {'PASS' if verdict else 'FAIL'}**", "",
             "Seeded sessions (rng 20261211): " + ", ".join(str(s) for s in seeded), "",
             f"Stratified symbols: {len(sample_syms)} (rank terciles). "
             f"Reconciled symbol-sessions: {n}.", "",
             "| Criterion | Result | Evidence |", "|---|---|---|"]
    for name, ok, ev in crit:
        lines.append(f"| {name} | {'PASS' if ok else 'FAIL'} | {ev} |")
    lines += ["", f"Special sessions enumerated: {special_n} symbol-sessions "
              "(Muhurat/extended; excluded from detection).",
              "", "Raw prices reconstructed by undoing dataset adjustment factors "
              "(adjustments.csv) before comparison; Bhavcopy close (VWAP convention) "
              "is not compared."]
    out = Path("reports/intraday/phase0-gate-2026-12-11.md")
    out.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0 if verdict else 2


def symbol_bars(sym, cfg, totals, exdates, dev_end):
    minutes = load_minutes([sym])
    if minutes.is_empty():
        return None, None
    minutes = apply_pit_adjustment(minutes, exdates, totals)
    minutes, _ = annotate_sessions(minutes)
    minutes = minutes.filter(pl.col("session") <= dev_end)
    bars = resample_15m(minutes, cfg)
    if bars.is_empty():
        return minutes, None
    bars = add_bar_features(bars, cfg)
    return minutes, bars


def cmd_study(args) -> int:
    cfg = BreakoutConfig.load()
    mem = pl.read_parquet(DATA / "u300t_membership.parquet")
    ever = json.loads((DATA / "ever_members.json").read_text())["symbols"]
    totals, exdates, _ = adjustment_tables()
    dev_end = date(2024, 12, 31)
    # look-ahead check first, per symbol (detector is per-symbol pure)
    cutoffs = [date(2023, 6, 30), date(2024, 6, 28), date(2024, 12, 20)]
    la_failures = []
    bars_cache = {}
    for sym in ever:
        minutes, bars = symbol_bars(sym, cfg, totals, exdates, dev_end)
        if bars is None:
            continue
        bars_cache[sym] = (minutes, bars)
        rep = check_events(bars, lambda b: detect_events(b, cfg), cutoffs)
        if not rep.clean:
            la_failures.append(f"{sym}: {rep.failures[:2]}")
    from algotrade.intraday.validation import IntradayLookaheadReport
    la = IntradayLookaheadReport(clean=not la_failures, cutoffs=cutoffs,
                                 failures=la_failures)
    print("look-ahead:", la.summary())
    if not la.clean:
        print("ABORT: look-ahead check failed")
        return 3
    frames = []
    for sym, (minutes, bars) in bars_cache.items():
        ev = detect_events(bars, cfg)
        if ev.is_empty():
            continue
        ev = ev.join(bars.select(["session", "bar_idx", "rel_volume",
                                  "gap_pct", "or_pos"]),
                     on=["session", "bar_idx"], how="left")
        ev = evaluate_symbol_events(ev, bars, minutes, cfg)
        frames.append(ev)
    events = pl.concat(frames) if frames else pl.DataFrame()
    print("raw episodes:", events.height)
    # membership filter (PIT)
    keymap = mem.select(["symbol", "key"]).unique()
    events = events.join(keymap, on="symbol", how="left").with_columns(
        pl.col("key").fill_null(pl.col("symbol")))
    events = events.join(mem.select(["key", "effective", "until", "rank"]),
                         on="key", how="left").filter(
        (pl.col("effective") <= pl.col("session"))
        & (pl.col("until") > pl.col("session")))
    events = events.drop(["effective", "until"])
    # F&O eligibility for shorts
    fno = pl.read_parquet(DATA / "fno_eligible.parquet")
    events = events.join(fno.with_columns(pl.lit(True).alias("fno_eligible")),
                         left_on=["symbol", "session"],
                         right_on=["symbol", "date"], how="left").with_columns(
        pl.col("fno_eligible").fill_null(False))
    tradeable = events.filter(
        (pl.col("direction") == "long") | pl.col("fno_eligible"))
    print("member episodes:", events.height, "tradeable:", tradeable.height)
    ev = tradeable
    ev.write_parquet(DATA / "dev_events.parquet")
    write_dev_report(ev, events, la, None)
    return 0


def write_dev_report(ev, all_events, la, special):
    def cl(df):
        return (df["symbol"] + "|" + df["session"].cast(pl.Utf8)).to_numpy()
    b1 = ev
    b2 = ev.filter(pl.col("b2"))
    b3 = ev.filter(pl.col("b3"))
    lines = ["# H-BRK-1 Dev Event Study — B1/B2/B3 (2022–2024)", "",
             "**Date:** 2026-12-11 · Dev window only; holdout 2025–2026 untouched.",
             f"Look-ahead check: {la.summary()}.", "",
             "## Event counts", "",
             f"- Member episodes (B1, after episode dedupe): {all_events.height}",
             f"- Tradeable (longs all; shorts F&O-eligible only): {ev.height}",
             f"- B2 episodes: {b2.height}; B3 episodes: {b3.height}", "",
             "## Net expectancy at +8 bars (liquid slippage tier)", "",
             "| Group | Episodes | Mean (bps) | 95% CI | Win rate |",
             "|---|---|---|---|---|",
             expectancy_row(b1, "net_8_liquid", "B1 basic"),
             expectancy_row(b2, "net_8_liquid", "B2 trend-aligned"),
             expectancy_row(b3, "net_8_liquid", "B3 pre-breakout structure"), "",
             "## Net expectancy at +8 bars (mid slippage tier)", "",
             "| Group | Episodes | Mean (bps) | 95% CI | Win rate |",
             "|---|---|---|---|---|",
             expectancy_row(b1, "net_8_mid", "B1 basic"),
             expectancy_row(b2, "net_8_mid", "B2 trend-aligned"),
             expectancy_row(b3, "net_8_mid", "B3 pre-breakout structure"), ""]
    # primary comparisons
    comps = []
    for name, g1, g2 in [("B2-B1", b2, b1), ("B3-B2", b3, b2), ("B3-B1", b3, b1)]:
        d, lo, hi, p = cluster_bootstrap_diff(
            g1["net_8_liquid"].to_numpy(), cl(g1),
            g2["net_8_liquid"].to_numpy(), cl(g2))
        comps.append((name, d, lo, hi, p))
    adj_p = holm([c[4] for c in comps])
    lines += ["## Primary comparisons (net +8 bars, liquid tier)", "",
              "| Comparison | Diff (bps) | 95% CI | p | Holm p |", "|---|---|---|---|---|"]
    for (name, d, lo, hi, p), hp in zip(comps, adj_p):
        lines.append(f"| {name} | {fmt_bps(d)} | [{fmt_bps(lo)}, {fmt_bps(hi)}] "
                     f"| {p:.3f} | {hp:.3f} |")
    # horizons table
    lines += ["", "## Expectancy by horizon (gross, bps)", "",
              "| Group | +1 | +2 | +4 | +8 | +16 | to 15:25 |",
              "|---|---|---|---|---|---|---|"]
    for label, g in [("B1", b1), ("B2", b2), ("B3", b3)]:
        cells = []
        for h in ["1", "2", "4", "8", "16", "sq"]:
            sub = g.filter(pl.col(f"ret_{h}").is_not_null())
            cells.append(fmt_bps(float(sub[f"ret_{h}"].mean())) if sub.height else "n/a")
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    # direction split
    lines += ["", "## Long/short split (net +8, liquid)", "",
              "| Group | Episodes | Mean (bps) | 95% CI | Win rate |",
              "|---|---|---|---|---|"]
    for label, g in [("B1 long", b1.filter(pl.col("direction") == "long")),
                     ("B1 short", b1.filter(pl.col("direction") == "short")),
                     ("B3 long", b3.filter(pl.col("direction") == "long")),
                     ("B3 short", b3.filter(pl.col("direction") == "short"))]:
        lines.append(expectancy_row(g, "net_8_liquid", label))
    # time of day
    lines += ["", "## Time of day (B3 net +8, liquid)", "",
              "| Bucket | Episodes | Mean (bps) | 95% CI | Win rate |",
              "|---|---|---|---|---|"]
    for bucket in ["09:30-10:30", "10:30-12:30", "12:30-14:00", "14:00-15:00"]:
        lines.append(expectancy_row(b3.filter(pl.col("bucket") == bucket),
                                    "net_8_liquid", bucket))
    # sub-periods
    lines += ["", "## Sub-periods (B3-B1 net +8, liquid)", "",
              "| Year | B3 episodes | B3-B1 (bps) | 95% CI |", "|---|---|---|---|"]
    subperiod_ok = 0
    for y in (2022, 2023, 2024):
        g3 = b3.filter(pl.col("session").dt.year() == y)
        g1 = b1.filter(pl.col("session").dt.year() == y)
        d, lo, hi, p = cluster_bootstrap_diff(
            g3["net_8_liquid"].to_numpy(), cl(g3), g1["net_8_liquid"].to_numpy(), cl(g1))
        if d == d and d > 0:
            subperiod_ok += 1
        lines.append(f"| {y} | {g3.height} | {fmt_bps(d)} | [{fmt_bps(lo)}, {fmt_bps(hi)}] |")
    # dose-response: fixed displacement bins on B1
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
    # rel-volume secondary split within B3
    lines += ["", "## Relative-volume split within B3 (secondary, net +8 liquid)", "",
              "| Split | Episodes | Mean (bps) | 95% CI | Win rate |",
              "|---|---|---|---|---|",
              expectancy_row(b3.filter(pl.col("rel_volume") >= 1.5),
                             "net_8_liquid", "rel-vol >= 1.5"),
              expectancy_row(b3.filter(pl.col("rel_volume") < 1.5),
                             "net_8_liquid", "rel-vol < 1.5"), ""]
    # MFE/MAE
    lines += ["## Excursion (to 15:25)", "",
              "| Group | Median MFE (bps) | Median MAE (bps) |", "|---|---|---|"]
    for label, g in [("B1", b1), ("B3", b3)]:
        lines.append(f"| {label} | {fmt_bps(float(g['mfe_sq'].median()))} "
                     f"| {fmt_bps(float(g['mae_sq'].median()))} |")
    # verdict §7
    d31 = comps[2]
    b3_liq = cluster_bootstrap_mean(b3["net_8_liquid"].to_numpy(), cl(b3))
    b3_mid = cluster_bootstrap_mean(b3["net_8_mid"].to_numpy(), cl(b3))
    underpowered = b3.height < 300
    dead = (d31[1] <= 0 <= d31[2] and d31[2] * 1e4 < 16) or \
           (b3_liq[0] <= 0 and b3_mid[0] <= 0)
    survives = (d31[0] > 0 and adj_p[2] < 0.05 and monotone and subperiod_ok >= 2)
    lines += ["", "## §7 verdict", "",
              f"- B3 independent episodes: {b3.height} "
              f"({'UNDERPOWERED (<300)' if underpowered else 'resolvable'})",
              f"- B3-B1 net +8 liquid: {fmt_bps(d31[0])} bps "
              f"[{fmt_bps(d31[1])}, {fmt_bps(d31[2])}], Holm p={adj_p[2]:.3f}",
              f"- B3 net expectancy: liquid {fmt_bps(b3_liq[0])} bps, "
              f"mid {fmt_bps(b3_mid[0])} bps",
              f"- Dose-response monotone: {monotone}; sub-periods positive: {subperiod_ok}/3",
              f"- **Verdict: {'UNDERPOWERED' if underpowered else ('DEAD (kill criteria met)' if dead else ('SURVIVES dev' if survives else 'DOES NOT SURVIVE (kill criteria not met, survival criteria not met)'))}**"]
    out = Path("reports/intraday/b1-b3-dev-2026-12-11.md")
    out.write_text("\n".join(lines) + "\n")
    print("\n".join(lines[-30:]))
    print("report written:", out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pull-data"); p.add_argument("--ever-members",
                        default="data/intraday/ever_members.json")
    sub.add_parser("build-fno")
    sub.add_parser("validate-universe")
    sub.add_parser("gate")
    sub.add_parser("study")
    args = ap.parse_args()
    return {"pull-data": cmd_pull_data, "build-fno": cmd_build_fno,
            "validate-universe": cmd_validate_universe, "gate": cmd_gate,
            "study": cmd_study}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
