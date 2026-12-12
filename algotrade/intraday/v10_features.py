#!/usr/bin/env python3
"""v10 quality-selection features on top of frozen v9 detections.
Spec: clean-chart-definitions-draft-v2-2026-12-12.md (approved 2026-12-12).
All features point-in-time at detection candle close."""
import bisect, statistics, sys
sys.path.insert(0, "/tmp/stage2"); sys.path.insert(0, "../detector")
from detector import atr14, ema_series, swings

def med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None

def adx14(daily):
    """Wilder ADX(14) aligned to daily bars."""
    n = len(daily); out = [None] * n
    if n < 30: return out
    tr, pdm, mdm = [0.0]*n, [0.0]*n, [0.0]*n
    for i in range(1, n):
        h, l, pc = daily[i]["h"], daily[i]["l"], daily[i-1]["c"]
        tr[i] = max(h-l, abs(h-pc), abs(l-pc))
        up, dn = h - daily[i-1]["h"], daily[i-1]["l"] - l
        pdm[i] = up if (up > dn and up > 0) else 0.0
        mdm[i] = dn if (dn > up and dn > 0) else 0.0
    def wilder(x):
        o = [None]*n; s = sum(x[1:15]); o[14] = s
        for i in range(15, n):
            s = s - s/14 + x[i]; o[i] = s
        return o
    str_, sp, sm = wilder(tr), wilder(pdm), wilder(mdm)
    dx = [None]*n
    for i in range(14, n):
        if str_[i]:
            pdi, mdi = 100*sp[i]/str_[i], 100*sm[i]/str_[i]
            dx[i] = 100*abs(pdi-mdi)/(pdi+mdi) if (pdi+mdi) else 0.0
    vals = [d for d in dx if d is not None]
    if len(vals) >= 14:
        a = sum(vals[:14])/14; idx = [i for i, d in enumerate(dx) if d is not None]
        out[idx[13]] = a
        for k in range(14, len(vals)):
            a = (a*13 + vals[k])/14; out[idx[k]] = a
    return out

class Ctx:
    def __init__(self, daily, bars):
        self.daily, self.bars = daily, bars
        self.atr15 = atr14(bars)
        self.datr = atr14(daily)
        self.ddates = [d["date"] for d in daily]
        self.didx = {d: i for i, d in enumerate(self.ddates)}
        self.bidx = {b["ts"]: i for i, b in enumerate(bars)}
        self.days = sorted({b["date"] for b in bars})
        self.sidx = {d: i for i, d in enumerate(self.days)}
        self.sess_open, self.sess_bars = {}, {}
        for i, b in enumerate(bars):
            self.sess_open.setdefault(b["date"], b["o"])
            self.sess_bars.setdefault(b["date"], []).append(i)
        # daily turnover from 15m close*volume (fallback daily c*v)
        self.dturn = []
        for d in daily:
            idxs = self.sess_bars.get(d["date"], [])
            self.dturn.append(sum(bars[i]["c"]*bars[i]["v"] for i in idxs) if idxs else d["c"]*d["v"])
        self.ema50 = ema_series([d["c"] for d in daily], 50)
        self.adx = adx14(daily)
        self.sw_low = swings(bars, "low"); self.sw_high = swings(bars, "high")
        # daily swings with confirm index (3-bar fractal)
        self.dsh, self.dsl = [], []
        for j in range(3, len(daily)-3):
            if all(daily[j]["h"] > daily[j+t]["h"] for t in (-3,-2,-1,1,2,3)):
                self.dsh.append((j, j+3, daily[j]["h"]))
            if all(daily[j]["l"] < daily[j+t]["l"] for t in (-3,-2,-1,1,2,3)):
                self.dsl.append((j, j+3, daily[j]["l"]))
        # slot history: time -> list of (date, volume, turnover)
        self.slots = {}
        for b in bars:
            self.slots.setdefault(b["time"], []).append((b["date"], b["v"], b["c"]*b["v"]))

    def prior_di(self, date):
        i = bisect.bisect_left(self.ddates, date)
        return i-1 if i > 0 else None

    def features(self, det, fno_eligible=None):
        bars, daily = self.bars, self.daily
        i = self.bidx[det["candle_start"]]; b = bars[i]
        date, direction, long = b["date"], det["direction"], det["direction"] == "long"
        pi = self.prior_di(date)
        datr = self.datr[pi] if pi is not None else None
        a15 = self.atr15[i-1] if i > 0 else None
        f = {}
        f["travel_1a"] = abs(b["c"]-daily[pi]["c"])/datr if datr else None
        f["travel_1b"] = abs(b["c"]-self.sess_open[date])/datr if datr else None
        edge = det["zone_top"] if long else det["zone_bottom"]
        f["disp_1c"] = ((b["c"]-edge) if long else (edge-b["c"]))/a15 if a15 else None
        f["range_1d"] = (b["h"]-b["l"])/a15 if a15 else None
        # approach 2a
        sws = self.sw_low if long else self.sw_high
        conf = [s for s in sws if s["confirm"] < i][-2:]
        if len(conf) == 2:
            zb = det["zone_bottom"] if long else det["zone_top"]
            if long:
                f["f2a"] = conf[1]["price"] > conf[0]["price"] and (zb-conf[1]["price"]) <= 1.0*(a15 or 0) and conf[1]["price"] <= zb + 1.0*(a15 or 0)
            else:
                f["f2a"] = conf[1]["price"] < conf[0]["price"] and (conf[1]["price"]-zb) <= 1.0*(a15 or 0) and conf[1]["price"] >= zb - 1.0*(a15 or 0)
        else:
            f["f2a"] = False
        # 2b contraction
        def nrng(j):
            a = self.atr15[j]
            return (bars[j]["h"]-bars[j]["l"])/a if a else None
        last8 = [nrng(j) for j in range(max(0,i-8), i)]
        prior24 = [nrng(j) for j in range(max(0,i-32), max(0,i-8))]
        m8, m24 = med(last8), med(prior24)
        f["f2b"] = bool(m8 is not None and m24 and m8 <= 0.8*m24)
        # 2c time near zone
        cnt = 0
        for j in range(max(0,i-8), i):
            if long:
                if det["zone_bottom"]-0.5*(a15 or 0) <= bars[j]["h"] <= det["zone_bottom"]: cnt += 1
            else:
                if det["zone_top"] <= bars[j]["l"] <= det["zone_top"]+0.5*(a15 or 0): cnt += 1
        f["f2c"] = cnt >= 4
        # 2d approach angle
        if i >= 9 and a15:
            prog = (bars[i-1]["c"]-bars[i-9]["c"]) if long else (bars[i-9]["c"]-bars[i-1]["c"])
            f["f2d"] = prog/a15 <= 1.5
            f["approach_prog"] = prog/a15
        else:
            f["f2d"] = False; f["approach_prog"] = None
        # 3a ADX / EMA slope alt
        f["adx"] = self.adx[pi] if pi is not None else None
        f["f3a"] = bool(f["adx"] is not None and f["adx"] >= 25)
        if pi is not None and pi >= 10 and self.ema50[pi] is not None and self.ema50[pi-10] is not None and datr:
            slope = (self.ema50[pi]-self.ema50[pi-10]) if long else (self.ema50[pi-10]-self.ema50[pi])
            f["f3a_alt"] = slope >= 0.5*datr
        else:
            f["f3a_alt"] = False
        # 3b chop overlap + efficiency, prior 5 sessions
        si = self.sidx[date]
        prior_days = self.days[max(0,si-5):si]
        idxs = [j for d in prior_days for j in self.sess_bars.get(d, [])]
        ov = []
        for j in idxs:
            if j == 0: continue
            r1 = bars[j]["h"]-bars[j]["l"]; r0 = bars[j-1]["h"]-bars[j-1]["l"]
            inter = max(0.0, min(bars[j]["h"], bars[j-1]["h"]) - max(bars[j]["l"], bars[j-1]["l"]))
            if min(r1, r0) > 0: ov.append(inter/min(r1, r0))
        f["overlap_share"] = (sum(1 for x in ov if x >= 0.70)/len(ov)) if ov else None
        f["f3b"] = bool(f["overlap_share"] is not None and f["overlap_share"] <= 0.60)
        closes = [bars[j]["c"] for j in idxs]
        if len(closes) > 2:
            moves = sum(abs(closes[k]-closes[k-1]) for k in range(1, len(closes)))
            f["eff_ratio"] = abs(closes[-1]-closes[0])/moves if moves else None
        else:
            f["eff_ratio"] = None
        f["f3b_alt"] = bool(f["eff_ratio"] is not None and f["eff_ratio"] >= 0.25)
        # 3c gap/news vertical
        ok3c = True
        for k in range(max(1, pi-2), pi+1) if pi is not None else []:
            da = self.datr[k-1]
            if da and abs(daily[k]["o"]-daily[k-1]["c"]) > 1.5*da: ok3c = False
        for d in self.days[max(0,si-2):si]:
            for j in self.sess_bars.get(d, []):
                if self.atr15[j-1] and (bars[j]["h"]-bars[j]["l"]) > 4*self.atr15[j-1]: ok3c = False
        f["f3c"] = ok3c
        # 3d swing orderliness
        f["f3d"] = self._orderly(pi, long)
        # 5a volume climax
        hist = [(v, t) for (d, v, t) in self.slots.get(b["time"], []) if d < date][-20:]
        vols = [v for v, t in hist if v and v > 0]
        if len(vols) >= 15 and med(vols):
            f["vol_ratio"] = b["v"]/med(vols)
            f["f5a"] = f["vol_ratio"] <= 4.0
        else:
            f["vol_ratio"] = None; f["f5a"] = True  # missing: no gate
        # 6a turnover floor prior 60 completed sessions
        f["turn60_cr"] = (med(self.dturn[max(0,pi-59):pi+1])/1e7) if pi is not None else None
        f["f6a"] = bool(f["turn60_cr"] is not None and f["turn60_cr"] >= 25)
        # 6b slot turnover median prior 20 valid sessions
        slot_turn = [t for v, t in hist]
        f["slot_turn_lakh"] = (med(slot_turn)/1e5) if slot_turn else None
        f["f6b"] = bool(f["slot_turn_lakh"] is not None and f["slot_turn_lakh"] >= 25)
        # 6c relative range proxy prior 5 sessions
        rr = [(bars[j]["h"]-bars[j]["l"])/bars[j]["c"] for j in idxs if bars[j]["c"]]
        f["rel_range"] = med(rr)
        f["f6c"] = bool(f["rel_range"] is not None and f["rel_range"] <= 0.006)
        # core gates
        f["g1a"] = bool(f["travel_1a"] is not None and f["travel_1a"] <= 1.0)
        f["g1b"] = bool(f["travel_1b"] is not None and f["travel_1b"] <= 1.0)
        f["g_trans_sideways"] = not (det["cls"].startswith("transition") and det["regime"] != "sideways")
        f["g6d"] = True if long else bool(fno_eligible)
        f["core"] = all([f["g1a"], f["g1b"], f["f6a"], f["f6b"], f["g6d"], f["g_trans_sideways"]])
        f["g1c"] = bool(f["disp_1c"] is not None and 0.5 <= f["disp_1c"] <= 1.5)
        f["g1d"] = bool(f["range_1d"] is not None and 1.5 <= f["range_1d"] <= 3.0)
        return f

    def _orderly(self, pi, long):
        if pi is None: return False
        hs = [(j, p) for j, c, p in self.dsh if c <= pi][-2:]
        ls = [(j, p) for j, c, p in self.dsl if c <= pi][-2:]
        if len(hs) < 2 or len(ls) < 2: return False
        if long and not (hs[1][1] > hs[0][1] and ls[1][1] > ls[0][1]): return False
        if not long and not (hs[1][1] < hs[0][1] and ls[1][1] < ls[0][1]): return False
        # retracement legs: sequence of swings in time order
        seq = sorted([(j, "H", p) for j, c, p in self.dsh if c <= pi] +
                     [(j, "L", p) for j, c, p in self.dsl if c <= pi])[-6:]
        for k in range(2, len(seq)):
            a, b_, c_ = seq[k-2], seq[k-1], seq[k]
            leg = abs(b_[2]-a[2]); ret = abs(c_[2]-b_[2])
            if leg > 0 and ret > 0.618*leg: return False
        return True
