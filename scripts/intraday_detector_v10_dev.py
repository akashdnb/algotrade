#!/usr/bin/env python3
"""v10 dev run per prereg 2026-12-12. Worker-side, /tmp/brk cached Stage2 data."""
import collections, csv, io, json, random, sys, time, zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
import pandas as pd, requests
sys.path.insert(0, "/tmp/stage2"); sys.path.insert(0, "/tmp/v10")
from detector import detect, daily_regimes
from metrics import detection_outcomes, label_rallies, recall, daily_atr_map
from v10_features import Ctx

BRK = Path("/tmp/brk")
SCORE_START, SCORE_END = "2022-04-01", "2024-12-31"
SEEDS = [20261212, 20261213, 20261214, 20261215, 20261216]
HDR = {"User-Agent": "Mozilla/5.0"}

mem = pd.read_parquet(BRK / "u300t_membership.parquet")
mem["effective"] = pd.to_datetime(mem["effective"]).dt.strftime("%Y-%m-%d")
mem["until"] = pd.to_datetime(mem["until"]).dt.strftime("%Y-%m-%d")
membership = {}
for _, r in mem.iterrows():
    membership.setdefault(r["symbol"], []).append((r["effective"], r["until"]))
def is_member(sym, date):
    return any(a <= date < b for a, b in membership.get(sym, []))
ever = json.loads((BRK / "ever_members.json").read_text())["symbols"]

def load_bars(sym):
    import polars as pl
    path = BRK / "min15" / f"{sym}.parquet"
    if not path.exists(): return None, None
    df = pl.read_parquet(path).sort("ts")
    bars = [dict(ts=r["ts"].strftime("%Y-%m-%dT%H:%M:%S+05:30"), date=r["ts"].strftime("%Y-%m-%d"),
                 time=r["ts"].strftime("%H:%M"), o=r["o"], h=r["h"], l=r["l"], c=r["c"], v=r["v"] or 0)
            for r in df.iter_rows(named=True)
            if "09:15" <= r["ts"].strftime("%H:%M") <= "15:15" and r["o"] and r["h"] >= r["l"]]
    if len(bars) < 500: return None, None
    dm = {}
    for b in bars:
        d = dm.setdefault(b["date"], dict(date=b["date"], o=b["o"], h=b["h"], l=b["l"], c=b["c"], v=0))
        d["h"] = max(d["h"], b["h"]); d["l"] = min(d["l"], b["l"]); d["c"] = b["c"]; d["v"] += b["v"]
    return bars, [dm[k] for k in sorted(dm)]

# ---------- F&O PIT eligibility (dev window) ----------
def fno_symbols_for(d):
    mon = d.strftime("%b").upper()
    legacy = (f"https://nsearchives.nseindia.com/content/historical/DERIVATIVES/"
              f"{d.year}/{mon}/fo{d.strftime('%d')}{mon}{d.year}bhav.csv.zip")
    udiff = (f"https://nsearchives.nseindia.com/content/fo/"
             f"BhavCopy_NSE_FO_0_0_0_{d.strftime('%Y%m%d')}_F_0000.csv.zip")
    import polars as pl
    for url, kind in ((udiff, "udiff"), (legacy, "legacy")):
        r = None
        for attempt in range(3):
            try:
                r = requests.get(url, headers=HDR, timeout=60)
                if r.status_code in (200, 404): break
            except Exception:
                r = None
            time.sleep(2*(attempt+1))
        try:
            if r is None or r.status_code != 200: continue
            z = zipfile.ZipFile(io.BytesIO(r.content))
            df = pl.read_csv(io.BytesIO(z.read(z.namelist()[0])), infer_schema_length=100000, ignore_errors=True)
            cols = {c.strip(): c for c in df.columns}
            if kind == "udiff" and "FinInstrmTp" in cols:
                sub = df.filter(pl.col(cols["FinInstrmTp"]).is_in(["STF", "STO"]))
                return d.isoformat(), sorted(set(sub[cols["TckrSymb"]].cast(pl.Utf8).str.strip_chars()))
            if kind == "legacy" and "INSTRUMENT" in cols:
                sub = df.filter(pl.col(cols["INSTRUMENT"]).is_in(["FUTSTK", "OPTSTK"]))
                return d.isoformat(), sorted(set(sub[cols["SYMBOL"]].cast(pl.Utf8).str.strip_chars()))
        except Exception:
            continue
    return d.isoformat(), None

def build_fno():
    cache = BRK / "fno_eligible_dev.json"
    if cache.exists(): return json.loads(cache.read_text())
    days = [date(2022,1,1)+timedelta(days=i) for i in range((date(2024,12,31)-date(2022,1,1)).days+1)]
    days = [d for d in days if d.weekday() < 5]
    got = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for ds, syms in ex.map(fno_symbols_for, days):
            if syms: got[ds] = syms
    sessions = sorted(got)
    elig = {}
    for i, ds in enumerate(sessions):
        union = set()
        for s in sessions[max(0,i-4):i+1]: union |= set(got[s])
        elig[ds] = sorted(union)
    print("fno sessions", len(sessions), "first", sessions[0], len(got[sessions[0]]),
          "last", sessions[-1], len(got[sessions[-1]]), flush=True)
    cache.write_text(json.dumps(elig))
    return elig

FNO = build_fno()
FNO_DATES = sorted(FNO)
import bisect
def fno_eligible(sym, date):
    i = bisect.bisect_right(FNO_DATES, date) - 1
    if i < 0: return False
    return sym in FNO[FNO_DATES[i]]

# ---------- pass 1: detections + features + outcomes + meta ----------
scored, meta, det_sess_dir = [], {}, set()
per_sym = {}   # sym -> (rallies, [indices into scored], bars_ref for recall rematch needs bars)
rallies_scored_total = 0
t0 = time.time()
for si, sym in enumerate(ever):
    bars, daily = load_bars(sym)
    if bars is None: continue
    regimes = daily_regimes(daily)
    ddates = [d["date"] for d in daily]
    datr_map = daily_atr_map(daily)
    dclose = {d["date"]: d["c"] for d in daily}
    def regime_for(date, regimes=regimes, ddates=ddates):
        prior = [d for d in ddates if d < date]
        return regimes[prior[-1]] if prior else "sideways"
    for date in ddates:
        if not (SCORE_START <= date <= SCORE_END) or not is_member(sym, date): continue
        prior = [d for d in ddates if d < date]
        if not prior: continue
        da = datr_map.get(prior[-1])
        if da and dclose[prior[-1]]:
            meta[(sym, date)] = (regime_for(date), da/dclose[prior[-1]])
    dets = detect(sym, daily, bars)
    rallies = label_rallies(daily, bars)
    ctx = Ctx(daily, bars)
    idxs = []
    for d in dets:
        date = d["candle_start"][:10]
        if not (SCORE_START <= date <= SCORE_END and is_member(sym, date)): continue
        d.update({f"out_{k}": v for k, v in detection_outcomes(d, daily, bars).items()})
        d["feat"] = ctx.features(d, fno_eligible=fno_eligible(sym, date))
        edge = d["zone_top"] if d["direction"] == "long" else d["zone_bottom"]
        elapsed = abs(d["detection_close"]-edge)
        remaining = (d["out_mfe_3"] or 0)*d["detection_close"]
        d["elapsed_share"] = elapsed/(elapsed+remaining) if (elapsed+remaining) > 0 else None
        idxs.append(len(scored)); scored.append(d)
        det_sess_dir.add((sym, date, d["direction"]))
    # rallies scored denominator (same as Stage 2)
    r_scored = [ri for ri, r in enumerate(rallies)
                if SCORE_START <= r["start_ts"][:10] <= SCORE_END and is_member(sym, r["start_ts"][:10])]
    rallies_scored_total += len(r_scored)
    per_sym[sym] = dict(rallies=rallies, r_scored=set(r_scored), idxs=idxs)
    if si % 50 == 0: print("pass1", si, sym, len(scored), round(time.time()-t0), flush=True)
print("scored", len(scored), "rallies_scored", rallies_scored_total, flush=True)

# recall rematch per subset: need bars per symbol again (reload)
def subset_recall(idxs_set):
    matched = 0
    for sym, info in per_sym.items():
        sub = [scored[i] for i in info["idxs"] if i in idxs_set]
        if not sub: continue
        bars, daily = load_bars(sym)
        mr, md = recall(sub, info["rallies"], bars)
        matched += len([ri for ri in mr if ri in info["r_scored"]])
    return matched

def agg(idxs, label, with_recall=True):
    rows = [scored[i] for i in idxs]
    n = len(rows)
    if not n: return dict(label=label, n=0)
    multi_rows = [r for r in rows if r["out_mfe_3"] is not None]
    def med(xs):
        xs = sorted(x for x in xs if x is not None)
        return round(xs[len(xs)//2], 4) if xs else None
    cnt = collections.Counter(r["symbol"] for r in rows)
    top10 = sum(v for _, v in cnt.most_common(10))/n
    out = dict(label=label, n=n,
               prec_intra=round(sum(r["out_precise_intraday"] for r in rows)/n, 4),
               prec_multi=round(sum(r["out_precise_multi"] for r in multi_rows)/max(1,len(multi_rows)), 4),
               failure=round(sum(r["out_failure"] for r in rows)/n, 4),
               median_travel1a=med([r["feat"]["travel_1a"] for r in rows]),
               median_elapsed_share=med([r["elapsed_share"] for r in rows]),
               liq_elig_share=round(sum(1 for r in rows if r["feat"]["f6a"] and r["feat"]["f6b"] and r["feat"]["g6d"])/n, 4),
               top10_share=round(top10, 4), symbols=len(cnt))
    if with_recall:
        m = subset_recall(set(idxs))
        out["rallies_matched"] = m
        out["recall"] = round(m/rallies_scored_total, 4) if rallies_scored_total else None
    return out

ALL = list(range(len(scored)))
def filt(fn): return [i for i in ALL if fn(scored[i]["feat"], scored[i])]
core_idxs = filt(lambda f, d: f["core"])
results = {}
results["v9"] = agg(ALL, "v9")
results["core"] = agg(core_idxs, "core")
print(json.dumps(results, indent=1), flush=True)

# ablation incremental
steps = [("1a", lambda f,d: f["g1a"]), ("+1b", lambda f,d: f["g1a"] and f["g1b"]),
         ("+6a", lambda f,d: f["g1a"] and f["g1b"] and f["f6a"]),
         ("+6b", lambda f,d: f["g1a"] and f["g1b"] and f["f6a"] and f["f6b"]),
         ("+6d", lambda f,d: f["g1a"] and f["g1b"] and f["f6a"] and f["f6b"] and f["g6d"]),
         ("+trans=core", lambda f,d: f["core"])]
results["ablation_incremental"] = [agg(filt(fn), name) for name, fn in steps]
# each core filter alone
alone = [("1a alone", lambda f,d: f["g1a"]), ("1b alone", lambda f,d: f["g1b"]),
         ("6a alone", lambda f,d: f["f6a"]), ("6b alone", lambda f,d: f["f6b"]),
         ("6d alone", lambda f,d: f["g6d"]), ("trans alone", lambda f,d: f["g_trans_sideways"])]
results["ablation_alone"] = [agg(filt(fn), name, with_recall=False) for name, fn in alone]
results["removed_by_trans"] = agg(filt(lambda f,d: not f["g_trans_sideways"]), "removed_by_trans", with_recall=False)
# experimental on core
exp = [("1c", "g1c"), ("1d", "g1d"), ("2a", "f2a"), ("2b", "f2b"), ("2c", "f2c"), ("2d", "f2d"),
       ("3a", "f3a"), ("3a_alt", "f3a_alt"), ("3b", "f3b"), ("3b_alt", "f3b_alt"),
       ("3c", "f3c"), ("3d", "f3d"), ("5a", "f5a"), ("6c", "f6c")]
results["experimental_on_core"] = []
for name, key in exp:
    idxs = [i for i in core_idxs if scored[i]["feat"][key]]
    results["experimental_on_core"].append(agg(idxs, f"core+{name}", with_recall=False))
combos = [("2a+2b", ("f2a","f2b")), ("2a+2c", ("f2a","f2c")), ("2b+2c", ("f2b","f2c"))]
results["approach_combos"] = []
for name, keys in combos:
    idxs = [i for i in core_idxs if all(scored[i]["feat"][k] for k in keys)]
    results["approach_combos"].append(agg(idxs, f"core+{name}", with_recall=False))
# core breakdowns
results["core_by_class"] = {k: agg([i for i in core_idxs if scored[i]["cls"]==k], k, with_recall=False)
                            for k in sorted({scored[i]["cls"] for i in core_idxs})}
results["core_by_direction"] = {k: agg([i for i in core_idxs if scored[i]["direction"]==k], k, with_recall=False)
                                for k in ("long","short")}
results["core_by_tier"] = {str(k): agg([i for i in core_idxs if scored[i]["tier"]==k], f"tier{k}", with_recall=False)
                           for k in (1,2)}
results["v9_by_class"] = {k: agg([i for i in ALL if scored[i]["cls"]==k], k, with_recall=False)
                          for k in sorted({scored[i]["cls"] for i in ALL})}
print("ablation done", round(time.time()-t0), flush=True)

# ---------- matched placebo for core (same construction as a17fe44) ----------
by_date = collections.defaultdict(list)
for (sym, date), (reg, ratio) in meta.items():
    by_date[date].append((ratio, sym))
bucket = {}
for date, lst in by_date.items():
    lst.sort()
    for k, (ratio, sym) in enumerate(lst):
        bucket[(sym, date)] = min(4, k*5//len(lst))
pools = collections.defaultdict(list)
for (sym, date), (reg, ratio) in meta.items():
    pools[(date, reg, bucket[(sym, date)])].append(sym)
for k in pools: pools[k].sort()
controls, unmatched = [], 0
for seed in SEEDS:
    rng = random.Random(seed)
    for di in core_idxs:
        d = scored[di]
        date, tod = d["candle_start"][:10], d["candle_start"][11:16]
        reg = meta.get((d["symbol"], date), (d["regime"], None))[0]
        bk = bucket.get((d["symbol"], date))
        cands = [s for s in pools.get((date, reg, bk), [])
                 if s != d["symbol"] and (s, date, d["direction"]) not in det_sess_dir]
        if not cands:
            unmatched += 1; continue
        controls.append(dict(det=di, seed=seed, sym=rng.choice(cands), date=date,
                             time=tod, direction=d["direction"]))
print("controls", len(controls), "unmatched", unmatched, flush=True)
by_sym = collections.defaultdict(list)
for c in controls: by_sym[c["sym"]].append(c)
for sym, cs in by_sym.items():
    bars, daily = load_bars(sym)
    if bars is None:
        for c in cs: c["missing"] = True
        continue
    idx = {(b["date"], b["time"]): j for j, b in enumerate(bars)}
    days = sorted({b["date"] for b in bars}); didx = {d: k for k, d in enumerate(days)}
    for c in cs:
        j = idx.get((c["date"], c["time"]))
        if j is None:
            c["missing"] = True; continue
        b = bars[j]
        pseudo = dict(candle_start=b["ts"], detection_close=b["c"], direction=c["direction"],
                      zone_top=b["h"], zone_bottom=b["l"])
        o = detection_outcomes(pseudo, daily, bars)
        c["prec_intra"] = o["precise_intraday"]; c["prec_multi"] = o["precise_multi"]
        c["failure"] = any((x["c"] < b["l"] if c["direction"] == "long" else x["c"] > b["h"])
                           for x in bars[j+1:] if didx[x["date"]] - didx[c["date"]] <= 3)
controls = [c for c in controls if not c.get("missing")]
ctrl_by_det = collections.defaultdict(list)
for c in controls: ctrl_by_det[c["det"]].append(c)
rows = []
for di in core_idxs:
    cs = ctrl_by_det.get(di, [])
    if not cs: continue
    d = scored[di]
    rows.append(dict(date=d["candle_start"][:10], cls=d["cls"], tier=d["tier"], direction=d["direction"],
                     det_intra=float(d["out_precise_intraday"]), det_multi=float(d["out_precise_multi"]),
                     det_fail=float(d["out_failure"]),
                     pla_intra=sum(c["prec_intra"] for c in cs)/len(cs),
                     pla_multi=sum(c["prec_multi"] for c in cs)/len(cs),
                     pla_fail=sum(c["failure"] for c in cs)/len(cs), n_ctrl=len(cs)))
def summarize(rs, label):
    if not rs: return dict(label=label, n=0)
    by_sess = collections.defaultdict(list)
    for r in rs: by_sess[r["date"]].append(r)
    sessions = list(by_sess); rng = random.Random(20261212)
    diffs = {k: [] for k in ("intra","multi","fail")}
    for _ in range(2000):
        flat = [r for grp in (by_sess[s] for s in (rng.choice(sessions) for _ in sessions)) for r in grp]
        n = len(flat)
        for k in diffs:
            diffs[k].append(sum(r[f"det_{k}"]-r[f"pla_{k}"] for r in flat)/n)
    def ci(v):
        v = sorted(v); return [round(v[int(0.025*len(v))],4), round(v[int(0.975*len(v))],4)]
    n = len(rs)
    return dict(label=label, n=n,
                det_intra=round(sum(r["det_intra"] for r in rs)/n,4),
                pla_intra=round(sum(r["pla_intra"] for r in rs)/n,4),
                diff_intra=round(sum(r["det_intra"]-r["pla_intra"] for r in rs)/n,4), ci_intra=ci(diffs["intra"]),
                det_multi=round(sum(r["det_multi"] for r in rs)/n,4),
                pla_multi=round(sum(r["pla_multi"] for r in rs)/n,4),
                diff_multi=round(sum(r["det_multi"]-r["pla_multi"] for r in rs)/n,4), ci_multi=ci(diffs["multi"]),
                det_fail=round(sum(r["det_fail"] for r in rs)/n,4),
                pla_fail=round(sum(r["pla_fail"] for r in rs)/n,4),
                diff_fail=round(sum(r["det_fail"]-r["pla_fail"] for r in rs)/n,4), ci_fail=ci(diffs["fail"]))
results["placebo_core"] = dict(
    overall=summarize(rows, "core"),
    by_class={k: summarize([r for r in rows if r["cls"]==k], k) for k in sorted({r["cls"] for r in rows})},
    by_direction={k: summarize([r for r in rows if r["direction"]==k], k) for k in ("long","short")},
    by_tier={str(k): summarize([r for r in rows if r["tier"]==k], f"tier{k}") for k in (1,2)},
    controls=len(controls), unmatched_draws=unmatched, rows_with_controls=len(rows))
results["rallies_scored"] = rallies_scored_total
(BRK / "v10_summary.json").write_text(json.dumps(results, indent=1))
with open(BRK / "v10_detections.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["symbol","candle_start","direction","cls","tier","regime","zone_bottom","zone_top",
                "detection_close","precise_intraday","precise_multi","failure","travel_1a","travel_1b",
                "turn60_cr","slot_turn_lakh","core","g1a","g1b","f6a","f6b","g6d","g_trans_sideways",
                "g1c","g1d","f2a","f2b","f2c","f2d","f3a","f3b","f3c","f3d","f5a","f6c","elapsed_share"])
    for d in sorted(scored, key=lambda x: x["candle_start"]):
        ft = d["feat"]
        w.writerow([d["symbol"], d["candle_start"], d["direction"], d["cls"], d["tier"], d["regime"],
                    d["zone_bottom"], d["zone_top"], d["detection_close"], d["out_precise_intraday"],
                    d["out_precise_multi"], d["out_failure"],
                    round(ft["travel_1a"],4) if ft["travel_1a"] is not None else "",
                    round(ft["travel_1b"],4) if ft["travel_1b"] is not None else "",
                    round(ft["turn60_cr"],2) if ft["turn60_cr"] is not None else "",
                    round(ft["slot_turn_lakh"],2) if ft["slot_turn_lakh"] is not None else "",
                    ft["core"], ft["g1a"], ft["g1b"], ft["f6a"], ft["f6b"], ft["g6d"],
                    ft["g_trans_sideways"], ft["g1c"], ft["g1d"], ft["f2a"], ft["f2b"], ft["f2c"],
                    ft["f2d"], ft["f3a"], ft["f3b"], ft["f3c"], ft["f3d"], ft["f5a"], ft["f6c"],
                    round(d["elapsed_share"],4) if d["elapsed_share"] is not None else ""])
print(json.dumps(results, indent=1))
print("DONE secs", round(time.time()-t0))
