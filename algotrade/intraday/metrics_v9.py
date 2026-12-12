#!/usr/bin/env python3
"""Stage 2 measurement per frozen v9 sections 8-9.

Precision (separate test): favourable move vs detection close —
  intraday: >=100bps closing-price excursion to 15:30 session close;
  multi-session: >=2x daily ATR (frozen prior session) max excursion over
  remainder of detection session + next 3 sessions.
Recall: independent significant rallies (>=2x daily ATR within 3 sessions
from confirmed intraday pivot, pullback separation >=0.5x daily ATR),
one-to-one matching, detection before 50% price progress.
"""
from __future__ import annotations
from algotrade.intraday.detector_v9 import atr14, swings, session_index

def daily_atr_map(daily):
    bars = [dict(h=d["h"], l=d["l"], c=d["c"]) for d in daily]
    a = atr14(bars)
    return {d["date"]: a[i] for i, d in enumerate(daily)}

def prior_daily_atr(daily, datr, date):
    prior = [d["date"] for d in daily if d["date"] < date]
    return datr.get(prior[-1]) if prior else None

def detection_outcomes(det, daily, bars):
    sidx = session_index(bars)
    days = sorted(sidx, key=lambda d: sidx[d])
    i = next(j for j, b in enumerate(bars) if b["ts"] == det["candle_start"])
    date = bars[i]["date"]; close = det["detection_close"]; long = det["direction"] == "long"
    datr = prior_daily_atr(daily, daily_atr_map(daily), date)
    out = dict(datr=datr)
    for h in (0, 1, 2, 3):
        end_day = days[min(sidx[date] + h, len(days) - 1)]
        seg = [b for b in bars[i + 1:] if b["date"] <= end_day]
        if not seg:
            out[f"mfe_{h}"] = out[f"mae_{h}"] = None; continue
        if long:
            out[f"mfe_{h}"] = (max(b["h"] for b in seg) - close) / close
            out[f"mae_{h}"] = (min(b["l"] for b in seg) - close) / close
        else:
            out[f"mfe_{h}"] = (close - min(b["l"] for b in seg)) / close
            out[f"mae_{h}"] = (close - max(b["h"] for b in seg)) / close
    sess = [b for b in bars if b["date"] == date]
    sess_close = sess[-1]["c"]
    out["intraday_close_excursion"] = ((sess_close - close) / close if long
                                       else (close - sess_close) / close)
    out["precise_intraday"] = out["intraday_close_excursion"] >= 0.01
    out["precise_multi"] = bool(datr and out["mfe_3"] is not None
                                and out["mfe_3"] * close >= 2 * datr)
    # failure: subsequent close back inside zone
    edge = det["zone_top"] if long else det["zone_bottom"]
    out["failure"] = any((b["c"] < edge if long else b["c"] > edge)
                         for b in bars[i + 1:] if sidx[b["date"]] - sidx[date] <= 3)
    return out

def label_rallies(daily, bars):
    """Significant rallies/declines, independent of detector zones (s9)."""
    sidx = session_index(bars); datr_map = daily_atr_map(daily)
    rallies = []
    for direction, kind in (("long", "low"), ("short", "high")):
        pivots = swings(bars, kind)
        last_peak_idx, last_peak_price = -1, None
        for p in pivots:
            if p["idx"] <= last_peak_idx: continue
            datr = prior_daily_atr(daily, datr_map, bars[p["idx"]]["date"])
            if not datr: continue
            # excursion within 3 sessions
            end = p["idx"]
            while end < len(bars) and sidx[bars[end]["date"]] - sidx[bars[p["idx"]]["date"]] <= 3:
                end += 1
            seg = [(j, bars[j]) for j in range(p["idx"], end)]
            if direction == "long":
                peak_j, peak_b = max(seg, key=lambda t: t[1]["h"]); peak = peak_b["h"]
                exc = peak - p["price"]
            else:
                peak_j, peak_b = min(seg, key=lambda t: t[1]["l"]); peak = peak_b["l"]
                exc = p["price"] - peak
            if exc < 2 * datr: continue
            # separation: pullback >=0.5x daily ATR after peak before next rally
            rallies.append(dict(direction=direction, start_idx=p["idx"],
                                confirm_idx=p["confirm"], start_ts=bars[p["idx"]]["ts"],
                                start_price=p["price"], peak_idx=peak_j,
                                peak_ts=bars[peak_j]["ts"], peak_price=peak, datr=datr))
            # advance past peak + required pullback
            j = peak_j; pulled = False
            while j < len(bars):
                if direction == "long" and peak - bars[j]["l"] >= 0.5 * datr: pulled = True; break
                if direction == "short" and bars[j]["h"] - peak >= 0.5 * datr: pulled = True; break
                j += 1
            last_peak_idx = j if pulled else len(bars)
    return sorted(rallies, key=lambda r: r["start_ts"])

def recall(detections, rallies, bars):
    """One-to-one matching; returns (matched_rally_ids, matched_det_ids)."""
    det_idx = {d["id"]: next(j for j, b in enumerate(bars) if b["ts"] == d["candle_start"])
               for d in detections}
    used, matched_r = set(), set()
    for ri, r in enumerate(sorted(rallies, key=lambda r: r["start_ts"])):
        cands = []
        for d in detections:
            if d["id"] in used or d["direction"] != r["direction"]: continue
            di = det_idx[d["id"]]
            if di <= r["confirm_idx"] or di > r["peak_idx"]: continue
            if r["direction"] == "long":
                prog = (d["detection_close"] - r["start_price"]) / (r["peak_price"] - r["start_price"])
            else:
                prog = (r["start_price"] - d["detection_close"]) / (r["start_price"] - r["peak_price"])
            if prog < 0.5: cands.append((d["candle_start"], d["id"]))
        if cands:
            cands.sort(); used.add(cands[0][1]); matched_r.add(ri)
    return matched_r, used

if __name__ == "__main__":
    from algotrade.intraday.detector_v9 import detect, load_upstox
    for sym in ["LENSKART", "JINDALSTEL", "SWIGGY", "OLAELEC"]:
        daily, bars = load_upstox(sym, base="../verify")
        dets = detect(sym, daily, bars)
        rallies = label_rallies(daily, bars)
        mr, md = recall(dets, rallies, bars)
        print(f"{sym}: detections={len(dets)} rallies={len(rallies)} "
              f"recall={len(mr)}/{len(rallies)}")
        for d in dets:
            o = detection_outcomes(d, daily, bars)
            print(" ", d["candle_start"][:16], d["direction"], d["cls"],
                  f"MFE0={o['mfe_0']*1e4:.0f}bps MFE3={o['mfe_3']*1e4:.0f}bps",
                  f"prec_intra={o['precise_intraday']} prec_multi={o['precise_multi']} fail={o['failure']}")
