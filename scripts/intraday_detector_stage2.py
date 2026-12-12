#!/usr/bin/env python3
"""Stage 2 dev run (2022-2024) for frozen v9 detector. Runs on worker in /tmp/algotrade."""
import json, os, sys, time
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor
from pathlib import Path
import requests

BRK = Path("/tmp/brk"); BRK.mkdir(exist_ok=True)
HDR = {"User-Agent": "Mozilla/5.0"}
SCORE_START, SCORE_END = "2022-04-01", "2024-12-31"
DATA_END = "2025-01-15"  # +3-session outcome window only

def stage_universe():
    if (BRK / "ever_members.json").exists():
        print("universe cached"); return
    os.system("cd /tmp/algotrade && python3 scripts/intraday_universe_bhavcopy.py > /tmp/brk/univ1.log 2>&1")
    print(open("/tmp/brk/univ1.log").read()[-1500:])
    os.system("cd /tmp/algotrade && python3 scripts/intraday_universe_u300t.py > /tmp/brk/univ2.log 2>&1")
    print(open("/tmp/brk/univ2.log").read()[-1500:])

def hf_map():
    cache = BRK / "hf_map.json"
    if cache.exists(): return json.loads(cache.read_text())
    r = requests.get("https://huggingface.co/api/datasets/Radha7/indian-stock-market-minute-data-stockwise?blobs=true",
                     headers=HDR, timeout=120); r.raise_for_status()
    m = {}
    for s in r.json()["siblings"]:
        p = s["rfilename"]
        if p.endswith("/minute.parquet"):
            parts = p.split("/")
            sym = parts[-2].split("__")[0] if parts[1] == "Stocks" else parts[-2]
            m.setdefault(sym, []).append(p)
    cache.write_text(json.dumps(m)); print("hf symbols:", len(m)); return m

def pull_one(args):
    sym, paths = args
    out = BRK / "min15" / f"{sym}.parquet"
    if out.exists(): return sym, "cached"
    import polars as pl
    from urllib.parse import quote
    frames = []
    for p in paths:
        url = f"https://huggingface.co/datasets/Radha7/indian-stock-market-minute-data-stockwise/resolve/main/{quote(p)}"
        for attempt in range(3):
            try:
                r = requests.get(url, headers=HDR, timeout=300); r.raise_for_status(); break
            except Exception:
                if attempt == 2: return sym, "download-failed"
                time.sleep(5)
        tmp = BRK / "tmp" / (sym + ".parquet"); tmp.parent.mkdir(exist_ok=True)
        tmp.write_bytes(r.content)
        try: df = pl.read_parquet(tmp)
        except Exception: return sym, "parquet-failed"
        frames.append(df)
    if not frames: return sym, "no-frames"
    df = pl.concat(frames, how="diagonal_relaxed") if len(frames) > 1 else frames[0]
    cols = {c.lower(): c for c in df.columns}
    ts = cols.get("timestamp") or cols.get("timestamp_utc") or cols.get("datetime") or cols.get("date")
    if ts is None: return sym, f"no-ts-col {df.columns}"
    df = df.rename({ts: "ts", cols["open"]: "o", cols["high"]: "h", cols["low"]: "l",
                    cols["close"]: "c", cols.get("volume", "volume"): "v"})
    if df["ts"].dtype == pl.Utf8:
        df = df.with_columns(pl.col("ts").str.to_datetime(time_zone="Asia/Kolkata", strict=False))
    elif str(df["ts"].dtype).find("UTC") >= 0 or "timestamp_utc" in str(ts):
        df = df.with_columns(pl.col("ts").dt.convert_time_zone("Asia/Kolkata"))
    df = df.filter((pl.col("ts") >= pl.datetime(2022, 1, 1, time_zone="Asia/Kolkata")) &
                   (pl.col("ts") < pl.datetime(2025, 1, 16, time_zone="Asia/Kolkata")))
    df = df.unique(subset=["ts"]).sort("ts")
    # resample 15m anchored 09:15
    df = (df.with_columns((pl.col("ts") - pl.duration(minutes=15)).dt.truncate("15m").alias("bucket"))
            .group_by("bucket").agg([pl.col("o").first(), pl.col("h").max(), pl.col("l").min(),
                                     pl.col("c").last(), pl.col("v").sum()])
            .with_columns((pl.col("bucket") + pl.duration(minutes=15)).alias("ts"))
            .drop("bucket").sort("ts"))
    out.parent.mkdir(exist_ok=True); df.write_parquet(out)
    return sym, f"ok {df.height}"

def stage_pull():
    ever = json.loads((BRK / "ever_members.json").read_text())["symbols"]
    m = hf_map()
    todo = [(s, m[s]) for s in ever if s in m]
    missing = [s for s in ever if s not in m]
    print(f"ever-members {len(ever)} in HF {len(todo)} missing {len(missing)} {missing[:20]}")
    (BRK / "missing.json").write_text(json.dumps(missing))
    done = {}
    with ThreadPoolExecutor(max_workers=16) as ex:
        for i, (sym, status) in enumerate(ex.map(pull_one, todo)):
            done[sym] = status
            if i % 100 == 0: print("pull", i, sym, status, flush=True)
    fails = {s: v for s, v in done.items() if not v.startswith(("ok", "cached"))}
    print("pull done, fails:", fails)
    (BRK / "pull_status.json").write_text(json.dumps(done))

def run_symbol(sym):
    import polars as pl
    sys.path.insert(0, "/tmp/stage2")
    from detector import detect
    from metrics import detection_outcomes, label_rallies, recall
    path = BRK / "min15" / f"{sym}.parquet"
    if not path.exists(): return sym, None
    df = pl.read_parquet(path).sort("ts")
    bars = [dict(ts=r["ts"].strftime("%Y-%m-%dT%H:%M:%S+05:30"), date=r["ts"].strftime("%Y-%m-%d"),
                 time=r["ts"].strftime("%H:%M"), o=r["o"], h=r["h"], l=r["l"], c=r["c"], v=r["v"] or 0)
            for r in df.iter_rows(named=True)
            if "09:15" <= r["ts"].strftime("%H:%M") <= "15:15" and r["o"] and r["h"] >= r["l"]]
    if len(bars) < 500: return sym, dict(error=f"only {len(bars)} bars")
    # daily from 15m
    daily_map = {}
    for b in bars:
        d = daily_map.setdefault(b["date"], dict(date=b["date"], o=b["o"], h=b["h"], l=b["l"], c=b["c"], v=0))
        d["h"] = max(d["h"], b["h"]); d["l"] = min(d["l"], b["l"]); d["c"] = b["c"]; d["v"] += b["v"]
    daily = [daily_map[k] for k in sorted(daily_map)]
    t0 = time.time()
    dets = detect(sym, daily, bars)
    rallies = label_rallies(daily, bars)
    # score-window + membership applied in aggregation; keep all, tag dates
    for d in dets:
        d.update({f"out_{k}": v for k, v in detection_outcomes(d, daily, bars).items()})
    mr, md = recall(dets, rallies, bars)
    for d in dets: d["matched_rally"] = d["id"] in md
    return sym, dict(dets=dets, rallies=[{k: r[k] for k in ("direction", "start_ts", "peak_ts")} for r in rallies],
                     matched_rallies=sorted(mr), n_bars=len(bars), secs=round(time.time() - t0, 1),
                     first=bars[0]["date"], last=bars[-1]["date"])

def stage_run():
    import pandas as pd
    ever = json.loads((BRK / "ever_members.json").read_text())["symbols"]
    mem = pd.read_parquet(BRK / "u300t_membership.parquet")
    mem["effective"] = pd.to_datetime(mem["effective"]).dt.strftime("%Y-%m-%d")
    mem["until"] = pd.to_datetime(mem["until"]).dt.strftime("%Y-%m-%d")
    membership = {}
    for _, r in mem.iterrows():
        membership.setdefault(r["symbol"], []).append((r["effective"], r["until"]))
    def is_member(sym, date):
        return any(a <= date < b for a, b in membership.get(sym, []))
    # benchmark one
    t0 = time.time(); sym0, res0 = run_symbol("RELIANCE")
    print("benchmark RELIANCE", res0 and (len(res0["dets"]), res0["secs"]), "wall", round(time.time() - t0, 1), flush=True)
    results = {}
    for i, sym in enumerate(ever):
        try:
            _, res = run_symbol(sym)
        except Exception as e:
            print("ERROR", sym, repr(e), flush=True); res = None
        if res: results[sym] = res
        if i % 25 == 0: print("run", i, sym, flush=True)
    # aggregate scored: member on date, in window, full +3 outcome (date<=2024-12-31 & data to Jan15)
    scored, rallies_scored, matched = [], 0, 0
    for sym, res in results.items():
        if "dets" not in res: continue
        for d in res["dets"]:
            date = d["candle_start"][:10]
            if SCORE_START <= date <= SCORE_END and is_member(sym, date):
                scored.append(d)
        # rallies: count those starting in window while member; matched subset
        for ri, r in enumerate(res["rallies"]):
            date = r["start_ts"][:10]
            if SCORE_START <= date <= SCORE_END and is_member(sym, date):
                rallies_scored += 1
                if ri in res["matched_rallies"]: matched += 1
    import collections, csv
    def agg(rows):
        n = len(rows)
        return dict(n=n,
                    prec_intra=round(sum(r["out_precise_intraday"] for r in rows) / n, 4) if n else None,
                    prec_multi=(round(sum(r["out_precise_multi"] for r in rows if r["out_mfe_3"] is not None)
                                      / max(1, sum(1 for r in rows if r["out_mfe_3"] is not None)), 4) if n else None),
                    n_no_outcome=sum(1 for r in rows if r["out_mfe_3"] is None),
                    failure_rate=round(sum(r["out_failure"] for r in rows) / n, 4) if n else None,
                    median_mfe3_bps=round(sorted(r["out_mfe_3"] for r in rows)[n // 2] * 1e4) if n else None)
    summary = dict(
        window=[SCORE_START, SCORE_END], symbols_run=len(results),
        symbols_with_dets=sum(1 for r in results.values() if r.get("dets")),
        detections=len(scored), overall=agg(scored),
        by_class={k: agg([d for d in scored if d["cls"] == k]) for k in sorted({d["cls"] for d in scored})},
        by_direction={k: agg([d for d in scored if d["direction"] == k]) for k in ("long", "short")},
        by_tier={str(k): agg([d for d in scored if d["tier"] == k]) for k in (1, 2)},
        rallies=rallies_scored, rallies_matched=matched,
        recall=round(matched / rallies_scored, 4) if rallies_scored else None)
    (BRK / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1))
    with open(BRK / "detections.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "candle_start", "direction", "cls", "tier", "regime", "zone_bottom",
                    "zone_top", "detection_close", "precise_intraday", "precise_multi", "failure",
                    "mfe_0_bps", "mfe_3_bps", "mae_3_bps", "matched_rally"])
        for d in sorted(scored, key=lambda x: x["candle_start"]):
            w.writerow([d["symbol"], d["candle_start"], d["direction"], d["cls"], d["tier"], d["regime"],
                        d["zone_bottom"], d["zone_top"], d["detection_close"], d["out_precise_intraday"],
                        d["out_precise_multi"], d["out_failure"], round((d["out_mfe_0"] or 0) * 1e4),
                        round((d["out_mfe_3"] or 0) * 1e4), round((d["out_mae_3"] or 0) * 1e4), d["matched_rally"]])

if __name__ == "__main__":
    stage = sys.argv[1]
    {"universe": stage_universe, "pull": stage_pull, "run": stage_run}[stage]()
