#!/usr/bin/env python3
"""Breakout detector implementing frozen definitions v9 (approved 2026-12-12).

Spec: ../detector-definitions-v9-2026-12-12.md
Interpretations where v9 is silent (documented in chart-verification report):
  - ATR-14: Wilder smoothing.
  - Daily swing: 3 bars each side, usable after 3 confirmation sessions.
  - Rejection: post-swing reversal >=1xATR (strong >=2x) before any close
    beyond the swing; ATR frozen at swing confirmation.
  - Section 4 ATR: ATR-14 through prior completed candle.
Point-in-time throughout: a detection at candle i uses only bars <= i,
regime from prior session close.
"""
from __future__ import annotations
from dataclasses import dataclass, field

# ---------- primitives ----------

def ema_series(vals, n):
    k = 2 / (n + 1); out = [None] * len(vals)
    if len(vals) < n: return out
    e = sum(vals[:n]) / n; out[n - 1] = e
    for i in range(n, len(vals)):
        e = vals[i] * k + e * (1 - k); out[i] = e
    return out

def atr14(bars):
    """Wilder ATR-14 aligned to bars; atr[i] uses bars up to i."""
    out = [None] * len(bars)
    if len(bars) <= 14: return out
    trs = [None]
    for i in range(1, len(bars)):
        b, p = bars[i], bars[i - 1]
        trs.append(max(b["h"] - b["l"], abs(b["h"] - p["c"]), abs(b["l"] - p["c"])))
    a = sum(trs[1:15]) / 14; out[14] = a
    for i in range(15, len(bars)):
        a = (a * 13 + trs[i]) / 14; out[i] = a
    return out

def daily_regimes(daily):
    """{date: regime} computed at that date's close (for use next session)."""
    closes = [d["c"] for d in daily]; e = ema_series(closes, 50)
    sh, sl = [], []  # (confirm_index, price)
    for j in range(3, len(daily) - 3):
        if all(daily[j]["h"] > daily[j + t]["h"] for t in (-3, -2, -1, 1, 2, 3)):
            sh.append((j + 3, daily[j]["h"]))
        if all(daily[j]["l"] < daily[j + t]["l"] for t in (-3, -2, -1, 1, 2, 3)):
            sl.append((j + 3, daily[j]["l"]))
    out = {}
    for i, d in enumerate(daily):
        if e[i] is None or i < 10 or e[i - 10] is None:
            out[d["date"]] = "sideways"; continue
        hs = [p for ci, p in sh if ci <= i][-2:]
        ls = [p for ci, p in sl if ci <= i][-2:]
        if len(hs) < 2 or len(ls) < 2:
            out[d["date"]] = "sideways"; continue
        up = closes[i] > e[i] and e[i] > e[i - 10] and hs[1] > hs[0] and ls[1] > ls[0]
        dn = closes[i] < e[i] and e[i] < e[i - 10] and hs[1] < hs[0] and ls[1] < ls[0]
        out[d["date"]] = "uptrend" if up else "downtrend" if dn else "sideways"
    return out

def swings(bars, kind):
    res = []
    for i in range(2, len(bars) - 2):
        if kind == "high" and all(bars[i]["h"] > bars[i + t]["h"] for t in (-2, -1, 1, 2)):
            res.append(dict(idx=i, price=bars[i]["h"], confirm=i + 2))
        if kind == "low" and all(bars[i]["l"] < bars[i + t]["l"] for t in (-2, -1, 1, 2)):
            res.append(dict(idx=i, price=bars[i]["l"], confirm=i + 2))
    return res

def rejection(bars, sw, atr, kind, upto):
    a = atr[sw["confirm"]]
    if not a: return None
    for j in range(sw["idx"] + 1, upto + 1):
        if kind == "high":
            if bars[j]["c"] > sw["price"]: return None
            drop = sw["price"] - bars[j]["l"]
            if drop >= 2 * a: return (2.0, j)
            if drop >= 1 * a: return (1.0, j)
        else:
            if bars[j]["c"] < sw["price"]: return None
            rise = bars[j]["h"] - sw["price"]
            if rise >= 2 * a: return (2.0, j)
            if rise >= 1 * a: return (1.0, j)
    return None

@dataclass
class Zone:
    kind: str; bottom: float; top: float; avail_idx: int; avail_ts: str
    n_swings: int; swings: list = field(default_factory=list)
    _touch: int = -1; _break: int = -1; _scanned: bool = False
    def _scan(self, bars):
        if self._scanned: return
        self._scanned = True
        for j in range(self.avail_idx + 1, len(bars)):
            b = bars[j]
            if self.kind == "high":
                if b["c"] > self.top: self._break = j; return
                if self._touch < 0 and b["h"] >= self.bottom: self._touch = j
            else:
                if b["c"] < self.bottom: self._break = j; return
                if self._touch < 0 and b["l"] <= self.top: self._touch = j
    def state_before(self, bars, idx):
        self._scan(bars)
        if 0 <= self._break < idx: return "broken"
        if 0 <= self._touch < idx: return "tested"
        return "virgin"

def build_zones(bars, kind, upto):
    """All zones formed with availability <= upto, per v9 section 3."""
    atr = atr14(bars)
    sws = [s for s in swings(bars, kind) if s["confirm"] <= upto and atr[s["confirm"]]]
    for s in sws:
        s["atr"] = atr[s["confirm"]]
        s["rej"] = rejection(bars, s, atr, kind, upto)
    clusters, formed = [], []
    for s in sws:
        placed = False
        for cl in clusters:
            if cl["formed"]: continue
            prices = [x["price"] for x in cl["swings"]] + [s["price"]]
            if max(prices) - min(prices) <= 0.5 * cl["anchor_atr"]:
                cl["swings"].append(s); placed = True; break
        if not placed:
            clusters.append(dict(swings=[s], anchor_atr=s["atr"], formed=False))
        for cl in clusters:
            if cl["formed"] or s not in cl["swings"]: continue
            rejs = [x for x in cl["swings"] if x["rej"] and x["rej"][1] <= upto]
            strong = [x for x in rejs if x["rej"][0] >= 2.0]
            if len(rejs) >= 2 or strong:
                use = strong[:1] if (strong and len(rejs) < 2) else rejs
                avail = max(max(x["confirm"], x["rej"][1]) for x in use)
                prices = [x["price"] for x in cl["swings"]]
                far = max(prices) if kind == "high" else min(prices)
                discarded = any(
                    (bars[j]["c"] > far if kind == "high" else bars[j]["c"] < far)
                    for j in range(cl["swings"][0]["idx"], avail))
                cl["formed"] = True
                if not discarded and avail <= upto:
                    formed.append(Zone(kind, min(prices), max(prices), avail,
                                       bars[avail]["ts"], len(cl["swings"]),
                                       [(bars[x["idx"]]["ts"], x["price"]) for x in cl["swings"]]))
    return formed, atr

def strong_candle(bars, i, atr, direction, zone):
    """v9 section 4. direction 'long' breaks supply top, 'short' demand bottom."""
    b = bars[i]; a = atr[i - 1] if i > 0 else None
    if not a or a <= 0: return False
    rng = b["h"] - b["l"]
    if rng <= 0 or rng < 1.5 * a: return False
    pos = (b["c"] - b["l"]) / rng
    if direction == "long":
        return b["c"] >= zone.top + 0.5 * a and pos >= 2 / 3
    return b["c"] <= zone.bottom - 0.5 * a and pos <= 1 / 3

ELIGIBLE = lambda t: "09:30" <= t <= "15:00"

def session_index(bars):
    days = sorted({b["date"] for b in bars})
    return {d: k for k, d in enumerate(days)}

def detect(symbol, daily, bars):
    """All v9 detections. Returns list of dicts."""
    regimes = daily_regimes(daily)
    daily_dates = [d["date"] for d in daily]
    import bisect as _bisect
    _reg_cache = {}
    def regime_for(date):
        r = _reg_cache.get(date)
        if r is None:
            k = _bisect.bisect_left(daily_dates, date)
            r = regimes[daily_dates[k - 1]] if k else "sideways"
            _reg_cache[date] = r
        return r
    sidx = session_index(bars)
    supply, atr = build_zones(bars, "high", len(bars) - 1)
    demand, _ = build_zones(bars, "low", len(bars) - 1)
    # NOTE: zones built with full-series rejection scan; availability timestamps
    # and state_before() enforce point-in-time use at each candle. Rejection
    # confirmation index is when the reversal completed, so no future info
    # enters eligibility. Truncation test verifies this.
    detections, seen = [], set()

    def emit(i, direction, cls, zone, evidence):
        key = (symbol, direction, round(zone.bottom, 4), round(zone.top, 4), zone.avail_ts, bars[i]["ts"])
        if key in seen: return
        seen.add(key)
        age = sidx[bars[i]["date"]] - sidx[zone.avail_ts[:10]]
        detections.append(dict(
            id=len(detections) + 1, symbol=symbol, direction=direction, cls=cls,
            candle_start=bars[i]["ts"], detection_close=bars[i]["c"],
            zone_bottom=zone.bottom, zone_top=zone.top, zone_avail=zone.avail_ts,
            zone_age_sessions=age, tier=2 if age >= 20 else 1 if age >= 2 else 0,
            regime=regime_for(bars[i]["date"]), volume=bars[i]["v"], evidence=evidence))

    # precompute trap-and-reclaim sequences (long): demand break -> reclaim
    trap_long = []   # (break_idx, reclaim_idx, level)
    for z in demand:
        level = z.bottom; broken_at = None
        for j in range(z.avail_idx + 1, len(bars)):
            if broken_at is None:
                if bars[j]["c"] < level: broken_at = j
            else:
                if bars[j]["c"] > level:
                    trap_long.append((broken_at, j, level)); break
    trap_short = []
    for z in supply:
        level = z.top; broken_at = None
        for j in range(z.avail_idx + 1, len(bars)):
            if broken_at is None:
                if bars[j]["c"] > level: broken_at = j
            else:
                if bars[j]["c"] < level:
                    trap_short.append((broken_at, j, level)); break

    for i, b in enumerate(bars):
        if not ELIGIBLE(b["time"]) or i == 0: continue
        reg = regime_for(b["date"])
        for direction, zones, want_regime, traps in (
                ("long", supply, "uptrend", trap_long),
                ("short", demand, "downtrend", trap_short)):
            a = atr[i - 1]
            if not a: continue
            rng = b["h"] - b["l"]
            if rng < 1.5 * a: continue
            pos = (b["c"] - b["l"]) / rng if rng else 0
            if direction == "long" and pos < 2 / 3: continue
            if direction == "short" and pos > 1 / 3: continue
            for z in zones:
                if z.avail_idx >= i: continue
                if direction == "long" and b["c"] < z.top + 0.5 * a: continue
                if direction == "short" and b["c"] > z.bottom - 0.5 * a: continue
                age = sidx[b["date"]] - sidx[z.avail_ts[:10]]
                if age < 2: continue  # Tier 1 minimum
                if z.state_before(bars, i) != "virgin": continue
                if reg == want_regime:
                    emit(i, direction, "continuation", z, "regime-match")
                    continue
                # transition 5A: trap-and-reclaim within 5 sessions, not invalidated
                ok = False
                for brk, rec, level in traps:
                    if rec >= i: continue
                    if sidx[b["date"]] - sidx[bars[brk]["date"]] > 5: continue
                    invalid = any(
                        (bars[j]["c"] < level if direction == "long" else bars[j]["c"] > level)
                        for j in range(rec + 1, i))
                    if not invalid:
                        ok = True; break
                if ok:
                    emit(i, direction, "transition-5A", z, "trap-and-reclaim")

    # ---- transition 5B base-break-retracement ----
    # Interpretation: detection candle displacement measured vs the pullback
    # swing high/low (close beyond swing +/- 0.5xATR), range/position as S4.
    def base_sequences(direction, zones):
        kind = "high" if direction == "long" else "low"
        pull_kind = "low" if direction == "long" else "high"
        for z in zones:
            # base break: first eligible S4 candle closing beyond zone while virgin
            for i, b in enumerate(bars):
                if i <= z.avail_idx or not ELIGIBLE(b["time"]): continue
                age = sidx[b["date"]] - sidx[z.avail_ts[:10]]
                if age < 2: continue
                if z.state_before(bars, i) != "virgin": break
                if not strong_candle(bars, i, atr, direction, z): continue
                # base: >=5 prior sessions sideways regime throughout
                base_days = [d for d in sorted(sidx) if sidx[d] < sidx[b["date"]]][-5:]
                if len(base_days) < 5 or any(regime_for(d) != "sideways" for d in base_days):
                    break
                if regime_for(b["date"]) == ("uptrend" if direction == "long" else "downtrend"):
                    break  # continuation territory, priority rule
                # first pullback: first confirmed swing after base break,
                # pivot within 3 sessions, below post-break high (long)
                post = [x for x in bars[i:] if x["date"] == b["date"]]
                extreme = max(x["h"] for x in post) if direction == "long" else min(x["l"] for x in post)
                edge = z.top if direction == "long" else z.bottom
                pull = None
                for s in swings(bars, pull_kind):
                    if s["idx"] <= i: continue
                    if sidx[bars[s["idx"]]["date"]] - sidx[b["date"]] > 3: break
                    if direction == "long" and s["price"] >= extreme: continue
                    if direction == "short" and s["price"] <= extreme: continue
                    pull = s; break
                if not pull: break
                # holding: no close beyond edge back inside through pullback confirm
                if any((bars[j]["c"] < edge if direction == "long" else bars[j]["c"] > edge)
                       for j in range(i + 1, pull["confirm"] + 1)):
                    break
                # detection swing: forms after pullback pivot, confirmed before candle
                det_swings = [s for s in swings(bars, kind) if s["idx"] > pull["idx"]]
                for s in det_swings:
                    pseudo = Zone(kind, s["price"], s["price"], s["confirm"], bars[s["confirm"]]["ts"], 1)
                    for k in range(s["confirm"] + 1, len(bars)):
                        if not ELIGIBLE(bars[k]["time"]): continue
                        if sidx[bars[k]["date"]] - sidx[b["date"]] > 6: break
                        if any((bars[j]["c"] < edge if direction == "long" else bars[j]["c"] > edge)
                               for j in range(i + 1, k)):
                            break
                        if strong_candle(bars, k, atr, direction, pseudo):
                            emit(k, direction, "transition-5B", z,
                                 f"base-break {b['ts'][:16]} pullback {bars[pull['idx']]['ts'][:16]}@{pull['price']} swing {bars[s['idx']]['ts'][:16]}@{s['price']}")
                            break
                    else:
                        continue
                    break
                break
    base_sequences("long", supply)
    base_sequences("short", demand)
    detections.sort(key=lambda d: d["candle_start"])
    for n, d in enumerate(detections, 1): d["id"] = n
    return detections

def load_upstox(sym, base="verify"):
    import json
    d = sorted(json.load(open(f"{base}/{sym}_daily.json")))
    m = sorted(json.load(open(f"{base}/{sym}_15m.json")))
    daily = [dict(date=c[0][:10], o=c[1], h=c[2], l=c[3], c=c[4], v=c[5]) for c in d]
    bars = [dict(ts=c[0], date=c[0][:10], time=c[0][11:16], o=c[1], h=c[2], l=c[3], c=c[4], v=c[5])
            for c in m if c[0][11:16] <= "15:15"]
    return daily, bars

if __name__ == "__main__":
    import sys
    for sym in sys.argv[1:] or ["LENSKART", "JINDALSTEL", "SWIGGY", "OLAELEC"]:
        daily, bars = load_upstox(sym, base="../verify")
        dets = detect(sym, daily, bars)
        print(f"{sym}: {len(dets)} detections over {bars[0]['date']}..{bars[-1]['date']}")
        for d in dets:
            print(" ", d["candle_start"][:16], d["direction"], d["cls"],
                  f"zone[{d['zone_bottom']:.2f},{d['zone_top']:.2f}] tier{d['tier']}",
                  f"close={d['detection_close']} regime={d['regime']}")
