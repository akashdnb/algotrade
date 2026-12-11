#!/usr/bin/env python3
"""Build U-300T PIT membership from NSE sec_bhavdata_full Bhavcopy.

Semi-annual: cut-offs 31 Jan / 31 Jul, effective last trading day of Mar / Sep.
Eligible: top-800 by 6m avg daily turnover, traded >=90% of window sessions,
listed >=1 month before cut-off. Universe: top-300 eligible by 6m avg turnover.
Keyed by ISIN when available (sec_bhavdata_full carries ISIN in recent years;
older files may not - fall back to symbol and bridge via ISIN map built from
files that have it).
"""
from __future__ import annotations
import io, json, sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
import pandas as pd
import requests

OUT = Path("/tmp/brk"); OUT.mkdir(parents=True, exist_ok=True)
START, END = date(2021, 1, 1), date(2026, 11, 30)
HDR = {"User-Agent": "Mozilla/5.0"}

def fetch(d: date):
    s = d.strftime("%d%m%Y")
    url = f"https://archives.nseindia.com/products/content/sec_bhavdata_full_{s}.csv"
    try:
        r = requests.get(url, headers=HDR, timeout=30)
        if r.status_code != 200:
            return None
        df = pd.read_csv(io.StringIO(r.text))
        df.columns = [c.strip() for c in df.columns]
        return d, df
    except Exception:
        return None

def main() -> int:
    cache = OUT / "bhav.parquet"
    if cache.exists():
        bhav = pd.read_parquet(cache)
        print("loaded cached bhav", bhav.shape)
    else:
        days = [START + timedelta(days=i) for i in range((END - START).days + 1)]
        days = [d for d in days if d.weekday() < 5]
        frames, ok = [], 0
        with ThreadPoolExecutor(max_workers=12) as ex:
            for res in ex.map(fetch, days):
                if res is None: continue
                d, df = res
                df["date"] = pd.Timestamp(d)
                frames.append(df); ok += 1
        print("sessions fetched:", ok)
        raw = pd.concat(frames, ignore_index=True)
        print("columns:", list(raw.columns))
        keep = [c for c in ["SYMBOL", "SERIES", "DATE1", "PREV_CLOSE", "OPEN_PRICE",
                            "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE", "TTL_TRD_QNTY",
                            "TURNOVER_LACS", "NO_OF_TRADES", "ISIN", "date"]
                if c in raw.columns]
        raw = raw[keep].copy()
        for c in raw.columns:
            if c != "date":
                raw[c] = raw[c].astype(str)
        raw.to_parquet(OUT / "bhav_raw.parquet")
        bhav = raw
    # normalise
    b = bhav.copy()
    b["symbol"] = b["SYMBOL"].astype(str).str.strip()
    b["series"] = b["SERIES"].astype(str).str.strip()
    b = b[b["series"] == "EQ"].copy()
    b["turnover"] = pd.to_numeric(b["TURNOVER_LACS"], errors="coerce") * 1e5
    b["close"] = pd.to_numeric(b["CLOSE_PRICE"], errors="coerce")
    b["date"] = pd.to_datetime(b["date"])
    if "ISIN" in b.columns:
        b["isin"] = b["ISIN"].astype(str).str.strip()
        b.loc[b["isin"].isin(["nan", "", "None"]), "isin"] = None
    else:
        b["isin"] = None
    print("EQ rows:", len(b), "isin coverage:", b["isin"].notna().mean())
    # bridge missing ISIN via symbol->isin map (mode per symbol)
    m = b.dropna(subset=["isin"]).groupby("symbol")["isin"].agg(lambda s: s.mode().iloc[0])
    b["isin"] = b["isin"].fillna(b["symbol"].map(m))
    b["key"] = b["isin"].fillna(b["symbol"])
    b = b.dropna(subset=["turnover"])
    b.to_parquet(OUT / "bhav_eq.parquet")
    sessions = sorted(b["date"].unique())
    print("sessions:", len(sessions), sessions[0], sessions[-1])

    def last_td(y, m):
        cand = [s for s in sessions if s.year == y and s.month == m]
        return max(cand) if cand else None

    reviews = []  # (cutoff, effective)
    for y in range(2021, 2027):
        for cm, em in [(1, 3), (7, 9)]:
            cutoff = pd.Timestamp(y, cm, 31 if cm == 1 else 31)
            eff = last_td(y, em)
            if eff is not None and cutoff <= pd.Timestamp(END):
                reviews.append((cutoff, eff))
    print("reviews:", [(str(c.date()), str(e.date())) for c, e in reviews])

    first_seen = b.groupby("key")["date"].min()
    members = []  # key, symbol(at review), eff, next_eff, rank, avg_turnover
    for i, (cutoff, eff) in enumerate(reviews):
        nxt = reviews[i + 1][1] if i + 1 < len(reviews) else pd.Timestamp(END) + pd.Timedelta(days=1)
        win_start = cutoff - pd.DateOffset(months=6)
        w = b[(b["date"] > win_start) & (b["date"] <= cutoff)]
        nsess = w["date"].nunique()
        g = w.groupby("key").agg(avg_turnover=("turnover", "mean"),
                                 n_days=("date", "nunique"),
                                 symbol=("symbol", "last")).reset_index()
        g["coverage"] = g["n_days"] / nsess
        g["listed_days"] = (cutoff - g["key"].map(first_seen)).dt.days
        elig = g[(g["coverage"] >= 0.90) & (g["listed_days"] >= 30)].copy()
        elig = elig.sort_values("avg_turnover", ascending=False).head(800)
        top = elig.head(300).copy()
        top["rank"] = range(1, len(top) + 1)
        for _, r in top.iterrows():
            members.append({"key": r["key"], "symbol": r["symbol"],
                            "effective": eff, "until": nxt, "rank": int(r["rank"]),
                            "avg_turnover": float(r["avg_turnover"]),
                            "cutoff": cutoff})
        print(f"cutoff {cutoff.date()} eff {eff.date()}: window sessions={nsess} eligible={len(elig)} members={len(top)}")
    mem = pd.DataFrame(members)
    mem.to_parquet(OUT / "u300t_membership.parquet")
    ever = sorted(mem["symbol"].unique())
    print("ever-member symbols:", len(ever))
    (OUT / "ever_members.json").write_text(json.dumps(
        {"symbols": ever, "keys": sorted(mem["key"].unique()),
         "reviews": [[str(c.date()), str(e.date())] for c, e in reviews]}, indent=1))
    # churn stats
    for (c, e) in reviews:
        cur = set(mem[mem.effective == e]["key"])
        print("review", e.date(), "n=", len(cur))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
