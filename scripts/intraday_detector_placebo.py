#!/usr/bin/env python3
"""Matched-placebo base-rate check per prereg 2026-12-12. Worker-side."""
import json, random, sys, time, collections, csv
from pathlib import Path
import pandas as pd
sys.path.insert(0, "/tmp/stage2")
from detector import detect, daily_regimes
from metrics import detection_outcomes, label_rallies, recall, daily_atr_map, prior_daily_atr

BRK = Path("/tmp/brk")
SCORE_START, SCORE_END = "2022-04-01", "2024-12-31"
SEEDS = [20261212, 20261213, 20261214, 20261215, 20261216]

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

# ---------- pass 1 ----------
scored = []            # detections with outcomes
meta = {}              # (sym,date) -> (regime, atr_ratio)
det_sess_dir = set()   # (sym,date,direction)
gap = collections.Counter()
base = collections.Counter(); base_n = collections.Counter()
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
            meta[(sym, date)] = (regime_for(date), da / dclose[prior[-1]])
    dets = detect(sym, daily, bars)
    rallies = label_rallies(daily, bars)
    mr, md = recall(dets, rallies, bars)
    # rally matched to which det: replicate matching to tag duplicates
    det_by_id = {d["id"]: d for d in dets}
    bar_idx = {b["ts"]: j for j, b in enumerate(bars)}
    matched_rally_of_det = {}
    used = set()
    for ri, r in enumerate(sorted(rallies, key=lambda r: r["start_ts"])):
        cands = []
        for d in dets:
            if d["id"] in used or d["direction"] != r["direction"]: continue
            di = bar_idx[d["candle_start"]]
            if di <= r["confirm_idx"] or di > r["peak_idx"]: continue
            prog = ((d["detection_close"] - r["start_price"]) / (r["peak_price"] - r["start_price"])
                    if r["direction"] == "long" else
                    (r["start_price"] - d["detection_close"]) / (r["start_price"] - r["peak_price"]))
            if prog < 0.5: cands.append((d["candle_start"], d["id"]))
        if cands:
            cands.sort(); used.add(cands[0][1]); matched_rally_of_det[cands[0][1]] = ri
    for d in dets:
        date = d["candle_start"][:10]
        if not (SCORE_START <= date <= SCORE_END and is_member(sym, date)): continue
        d.update({f"out_{k}": v for k, v in detection_outcomes(d, daily, bars).items()})
        d["matched"] = d["id"] in md
        scored.append(d)
        det_sess_dir.add((sym, date, d["direction"]))
        # gap decomposition for multi-precise
        if d["out_precise_multi"]:
            if d["matched"]:
                gap["matched"] += 1
            else:
                di = bar_idx[d["candle_start"]]
                cat = "unmatched"
                for ri, r in enumerate(sorted(rallies, key=lambda r: r["start_ts"])):
                    if r["direction"] != d["direction"]: continue
                    if r["start_idx"] <= di <= r["peak_idx"] or (r["confirm_idx"] < di and di <= r["peak_idx"]):
                        prog = ((d["detection_close"] - r["start_price"]) / (r["peak_price"] - r["start_price"])
                                if r["direction"] == "long" else
                                (r["start_price"] - d["detection_close"]) / (r["start_price"] - r["peak_price"]))
                        if prog < 0.5 and di > r["confirm_idx"]:
                            cat = "duplicate"; break
                        cat = "late"
                gap[cat] += 1
    # unconditional base rates: eligible candles, member sessions in window
    days = sorted({b["date"] for b in bars})
    didx = {d: k for k, d in enumerate(days)}
    sess_close, sess_maxh, sess_minl = {}, {}, {}
    for b in bars:
        sess_close[b["date"]] = b["c"]
        sess_maxh[b["date"]] = max(sess_maxh.get(b["date"], 0), b["h"])
        sess_minl[b["date"]] = min(sess_minl.get(b["date"], 1e18), b["l"])
    # suffix max/min within session
    suf_h, suf_l = {}, {}
    cur_h, cur_l, cur_d = -1, 1e18, None
    for j in range(len(bars) - 1, -1, -1):
        b = bars[j]
        if b["date"] != cur_d: cur_h, cur_l, cur_d = -1, 1e18, b["date"]
        suf_h[j], suf_l[j] = cur_h, cur_l
        cur_h = max(cur_h, b["h"]); cur_l = min(cur_l, b["l"])
    for j, b in enumerate(bars):
        date = b["date"]
        if not (SCORE_START <= date <= SCORE_END and "09:30" <= b["time"] <= "15:00"
                and is_member(sym, date)): continue
        da = prior_daily_atr(daily, datr_map, date)
        if not da: continue
        nxt = days[didx[date] + 1:didx[date] + 4]
        if len(nxt) < 3: continue
        fwd_h = max([suf_h[j]] + [sess_maxh[d] for d in nxt])
        fwd_l = min([suf_l[j]] + [sess_minl[d] for d in nxt])
        sc = sess_close[date]
        for direction in ("long", "short"):
            base_n[direction] += 1
            if direction == "long":
                if (sc - b["c"]) / b["c"] >= 0.01: base[(direction, "intra")] += 1
                if fwd_h - b["c"] >= 2 * da: base[(direction, "multi")] += 1
            else:
                if (b["c"] - sc) / b["c"] >= 0.01: base[(direction, "intra")] += 1
                if b["c"] - fwd_l >= 2 * da: base[(direction, "multi")] += 1
    if si % 50 == 0: print("pass1", si, sym, round(time.time() - t0), flush=True)
print("scored dets", len(scored), "gap", dict(gap), "base_n", dict(base_n), flush=True)

# ATR quintile buckets per session among members with meta
by_date = collections.defaultdict(list)
for (sym, date), (reg, ratio) in meta.items():
    by_date[date].append((ratio, sym))
bucket = {}
for date, lst in by_date.items():
    lst.sort()
    for k, (ratio, sym) in enumerate(lst):
        bucket[(sym, date)] = min(4, k * 5 // len(lst))
# candidate pools: (date, regime, bucket) -> [sym]
pools = collections.defaultdict(list)
for (sym, date), (reg, ratio) in meta.items():
    pools[(date, reg, bucket[(sym, date)])].append(sym)
for k in pools: pools[k].sort()

# ---------- sample controls ----------
controls = []  # dict(det_index, seed, sym, date, time, direction)
unmatched = 0
for seed in SEEDS:
    rng = random.Random(seed)
    for di, d in enumerate(scored):
        date, tod = d["candle_start"][:10], d["candle_start"][11:16]
        reg = meta.get((d["symbol"], date), (d["regime"], None))[0]
        bk = bucket.get((d["symbol"], date))
        cands = [s for s in pools.get((date, reg, bk), [])
                 if s != d["symbol"] and (s, date, d["direction"]) not in det_sess_dir]
        if not cands:
            unmatched += 1; continue
        controls.append(dict(det=di, seed=seed, sym=rng.choice(cands), date=date,
                             time=tod, direction=d["direction"]))
print("controls", len(controls), "unmatched draws", unmatched, flush=True)

# ---------- score controls grouped by symbol ----------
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
        c["mfe3"] = o["mfe_3"]; c["mae3"] = o["mae_3"]
        # failure proxy per prereg
        c["failure"] = any((x["c"] < b["l"] if c["direction"] == "long" else x["c"] > b["h"])
                           for x in bars[j + 1:] if didx[x["date"]] - didx[c["date"]] <= 3)
controls = [c for c in controls if not c.get("missing")]
print("controls scored", len(controls), flush=True)

# per-detection placebo means
ctrl_by_det = collections.defaultdict(list)
for c in controls: ctrl_by_det[c["det"]].append(c)
rows = []
for di, d in enumerate(scored):
    cs = ctrl_by_det.get(di, [])
    if not cs: continue
    rows.append(dict(date=d["candle_start"][:10], cls=d["cls"], tier=d["tier"],
                     direction=d["direction"],
                     det_intra=float(d["out_precise_intraday"]), det_multi=float(d["out_precise_multi"]),
                     det_fail=float(d["out_failure"]), det_mfe3=d["out_mfe_3"] or 0,
                     pla_intra=sum(c["prec_intra"] for c in cs) / len(cs),
                     pla_multi=sum(c["prec_multi"] for c in cs) / len(cs),
                     pla_fail=sum(c["failure"] for c in cs) / len(cs),
                     pla_mfe3=sum(c["mfe3"] or 0 for c in cs) / len(cs), n_ctrl=len(cs)))

def summarize(rs, label):
    if not rs: return dict(label=label, n=0)
    # session-cluster bootstrap of paired diffs
    by_sess = collections.defaultdict(list)
    for r in rs: by_sess[r["date"]].append(r)
    sessions = list(by_sess)
    rng = random.Random(20261212)
    diffs = {k: [] for k in ("intra", "multi", "fail", "mfe3")}
    for _ in range(2000):
        samp = [by_sess[s] for s in (rng.choice(sessions) for _ in sessions)]
        flat = [r for grp in samp for r in grp]
        n = len(flat)
        diffs["intra"].append(sum(r["det_intra"] - r["pla_intra"] for r in flat) / n)
        diffs["multi"].append(sum(r["det_multi"] - r["pla_multi"] for r in flat) / n)
        diffs["fail"].append(sum(r["det_fail"] - r["pla_fail"] for r in flat) / n)
        diffs["mfe3"].append(sum(r["det_mfe3"] - r["pla_mfe3"] for r in flat) / n)
    def ci(v):
        v = sorted(v); return [round(v[int(0.025 * len(v))], 4), round(v[int(0.975 * len(v))], 4)]
    n = len(rs)
    return dict(label=label, n=n, sessions=len(sessions),
                det_intra=round(sum(r["det_intra"] for r in rs) / n, 4),
                pla_intra=round(sum(r["pla_intra"] for r in rs) / n, 4),
                diff_intra=round(sum(r["det_intra"] - r["pla_intra"] for r in rs) / n, 4),
                ci_intra=ci(diffs["intra"]),
                det_multi=round(sum(r["det_multi"] for r in rs) / n, 4),
                pla_multi=round(sum(r["pla_multi"] for r in rs) / n, 4),
                diff_multi=round(sum(r["det_multi"] - r["pla_multi"] for r in rs) / n, 4),
                ci_multi=ci(diffs["multi"]),
                det_fail=round(sum(r["det_fail"] for r in rs) / n, 4),
                pla_fail=round(sum(r["pla_fail"] for r in rs) / n, 4),
                diff_fail=round(sum(r["det_fail"] - r["pla_fail"] for r in rs) / n, 4),
                ci_fail=ci(diffs["fail"]),
                median_det_mfe3_bps=round(sorted(r["det_mfe3"] for r in rs)[n // 2] * 1e4),
                median_pla_mfe3_bps=round(sorted(r["pla_mfe3"] for r in rs)[n // 2] * 1e4))

summary = dict(
    overall=summarize(rows, "overall"),
    by_class={k: summarize([r for r in rows if r["cls"] == k], k)
              for k in sorted({r["cls"] for r in rows})},
    by_tier={str(k): summarize([r for r in rows if r["tier"] == k], f"tier{k}") for k in (1, 2)},
    by_direction={k: summarize([r for r in rows if r["direction"] == k], k)
                  for k in ("long", "short")},
    base_rates={d: dict(n_candles=base_n[d],
                        intra=round(base[(d, "intra")] / base_n[d], 4),
                        multi=round(base[(d, "multi")] / base_n[d], 4))
                for d in ("long", "short")},
    gap_decomposition=dict(gap),
    precise_multi_total=sum(1 for d in scored if d["out_precise_multi"]),
    matched_total=sum(1 for d in scored if d["matched"]),
    detections=len(scored), rows_with_controls=len(rows),
    controls=len(controls), unmatched_draws=unmatched)
(BRK / "placebo_summary.json").write_text(json.dumps(summary, indent=1))
with open(BRK / "placebo_rows.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
print(json.dumps(summary, indent=1))
