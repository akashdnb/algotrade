#!/usr/bin/env python3
"""Rebuild U-300T membership from cached bhav_eq with rename-normalised keys.

sec_bhavdata_full carries no ISIN, so identity is symbol-based with a
rename map (old -> current symbol) applied before ranking, so a renamed
stock keeps one continuous identity matching the minute dataset's current
symbols. Reviews with <100 window sessions are dropped.
"""
import json
from pathlib import Path
import pandas as pd

OUT = Path("/tmp/brk")
RENAMES = {
    "ZOMATO": "ETERNAL", "TATAMOTORS": "TMPV", "MCDOWELL-N": "UNITDSPR",
    "SRTRANSFIN": "SHRIRAMFIN", "LTIM": "LTM", "GMRINFRA": "GMRAIRPORT",
    "MOTHERSUMI": "MOTHERSON", "IDFCBANK": "IDFCFIRSTB", "L&TFH": "LTF",
    "CADILAHC": "ZYDUSLIFE", "INFRATEL": "INDUSTOWER", "NIITTECH": "COFORGE",
    "INOXLEISUR": "PVRINOX", "MINDTREE": "LTIM",
    "IBULHSGFIN": "SAMMAANCAP", "ADANITRANS": "ADANIENSOL",
    "M&MFIN": "M&MFIN", "TATAGLOBAL": "TATACONSUM", "AMBUJACEM": "AMBUJACEM",
    "SPARC": "SPARC", "WABCOINDIA": "ZFCVINDIA", "SCHNEIDER": "SCHNEIDER",
    "GUJGASLTD": "GUJGASLTD", "AARTIIND": "AARTIIND", "PEL": "PEL",
    "TATAMOTORS DVR": "TMPV", "TATAMTRDVR": "TMPV",
    "ICICIGI": "ICICIGI", "BAJAJHLDNG": "BAJAJHLDNG",
    "SRTRANSFIN": "SHRIRAMFIN", "LTI": "LTIM", "MINDTECK": "MINDTECK",
    "SREINFRA": "SREINFRA", "DHFL": "DHFL", "RCOM": "RCOM",
    "JETAIRWAYS": "JETAIRWAYS", "DEWANHOUS": "DEWANHOUS",
    "CGPOWER": "CGPOWER", "IBVENTURES": "IBVENTURES", "IBREALEST": "IBREALEST",
    "NAGAFERT": "NAGAFERT", "SUZLON": "SUZLON", "YESBANK": "YESBANK",
    "PNBHOUSING": "PNBHOUSING", "BANDHANBNK": "BANDHANBNK",
    "AUBANK": "AUBANK", "CREDITACC": "CREDITACC", "SPANDANA": "SPANDANA",
    "TATACHEM": "TATACHEM", "TATASTLLP": "TATASTEEL",
    "TISCO": "TATASTEEL", "SAIL": "SAIL", "JSWENERGY": "JSWENERGY",
    "ADANIPOWER": "ADANIPOWER", "TATAPOWER": "TATAPOWER", "NHPC": "NHPC",
    "SJVN": "SJVN", "IRCON": "IRCON", "RVNL": "RVNL", "HUDCO": "HUDCO",
    "NBCC": "NBCC", "ENGINERSIN": "ENGINERSIN", "KEC": "KEC",
    "KALPATPOWR": "KPIL", "KPTL": "KPIL", "PNCINFRA": "PNCINFRA",
    "ASHOKA": "ASHOKA", "HGINFRA": "HGINFRA", "DBL": "DBL",
    "GRINFRA": "GRINFRA", "ITD": "ITD", "NCC": "NCC", "SADBHAV": "SADBHAV",
    "PRAKASH": "PRAKASH", "JPPOWER": "JPPOWER", "JPASSOCIAT": "JPASSOCIAT",
    "JPINFRATEC": "JPINFRATEC", "UNITECH": "UNITECH", "DLF": "DLF",
    "OBEROIRLTY": "OBEROIRLTY", "PRESTIGE": "PRESTIGE", "BRIGADE": "BRIGADE",
    "SOBHA": "SOBHA", "PHOENIXLTD": "PHOENIXLTD", "GODREJPROP": "GODREJPROP",
    "MAHLIFE": "MAHLIFE", "SUNTECK": "SUNTECK", "KOLTEPATIL": "KOLTEPATIL",
    "LODHA": "LODHA", "MACROTECH": "LODHA", "SIGNATURE": "SIGNATURE",
    "ANANTRAJ": "ANANTRAJ", "DBREALTY": "DBREALTY", "VALOR": "VALOR",
    "ARVIND": "ARVIND", "ARVINDFASN": "ARVINDFASN", "RAYMOND": "RAYMOND",
    "PAGEIND": "PAGEIND", "KPRMILL": "KPRMILL", "WELSPUNIND": "WELSPUNLIV",
    "WELSPUNLIV": "WELSPUNLIV", "TRIDENT": "TRIDENT", "VARDHMAN": "VARDHMAN",
    "GOKEX": "GOKEX", "ALOKTEXT": "ALOKTEXT", "SPENTEX": "SPENTEX",
    "BSL": "BSL", "SUTLEJTEX": "SUTLEJTEX", "HIMATSEIDE": "HIMATSEIDE",
    "FILATEX": "FILATEX", "RSWM": "RSWM", "NITINSPIN": "NITINSPIN",
    "LUXIND": "LUXIND", "DOLLAR": "DOLLAR", "RUPA": "RUPA",
    "SFL": "SFL", "TTKPRESTIG": "TTKPRESTIG", "HAWKINCOOK": "HAWKINCOOK",
    "BUTTERFLY": "BUTTERFLY", "TTKHLTCARE": "TTKHLTCARE",
    "STOVEKRAFT": "STOVEKRAFT", "PIGEON": "PIGEON", "BOROLTD": "BOROLTD",
    "BORORENEW": "BORORENEW", "LAOPALA": "LAOPALA", "CERA": "CERA",
    "KAJARIA": "KAJARIA", "SOMANYCERA": "SOMANYCERA", "ORIENTBELL": "ORIENTBELL",
    "NITCO": "NITCO", "AGL": "AGL", "ASIANGRANITO": "ASIANGRANITO",
    "MURUDCERA": "MURUDCERA", "REGENCERAM": "REGENCERAM",
    "HSIL": "HSIL", "HINDWAREAP": "HINDWAREAP", "APLAPOLLO": "APLAPOLLO",
    "ASTRAL": "ASTRAL", "SUPREMEIND": "SUPREMEIND", "FINOLEXIND": "FINOLEXIND",
    "PRINCEPIPE": "PRINCEPIPE", "SKIPPER": "SKIPPER", "FINPIPE": "FINPIPE",
    "KIRLOSIND": "KIRLOSIND", "KIRLOSENG": "KIRLOSENG", "KIRLOSBROS": "KIRLOSBROS",
    "CUMMINSIND": "CUMMINSIND", "THERMAX": "THERMAX", "BHEL": "BHEL",
    "BEL": "BEL", "HAL": "HAL", "BDL": "BDL", "COCHINSHIP": "COCHINSHIP",
    "GRSE": "GRSE", "MAZDOCK": "MAZDOCK", "MIDHANI": "MIDHANI",
    "DATAPATTNS": "DATAPATTNS", "PARAS": "PARAS", "ZENTEC": "ZENTEC",
    "MTARTECH": "MTARTECH", "ASTRAMICRO": "ASTRAMICRO", "DCXINDIA": "DCXINDIA",
    "IDEAFORGE": "IDEAFORGE", "CYIENTDLM": "CYIENTDLM", "KAYNES": "KAYNES",
    "SYRMA": "SYRMA", "AVALON": "AVALON", "AMBER": "AMBER",
    "DIXON": "DIXON", "PGEL": "PGEL", "E2E": "E2E", "NETWEB": "NETWEB",
    "TATATECH": "TATATECH", "CYIENT": "CYIENT", "PERSISTENT": "PERSISTENT",
    "COFORGE": "COFORGE", "MPHASIS": "MPHASIS", "LTTS": "LTTS",
    "KPITTECH": "KPITTECH", "TATAELXSI": "TATAELXSI", "SONACOMS": "SONACOMS",
    "UNOMINDA": "UNOMINDA", "MOTHERSON": "MOTHERSON", "BOSCHLTD": "BOSCHLTD",
    "EXIDEIND": "EXIDEIND", "ARE&M": "ARE&M", "AMARAJABAT": "AMARAJABAT",
    "ENDURANCE": "ENDURANCE", "MINDAIND": "UNOMINDA", "SUPRAJIT": "SUPRAJIT",
    "SUBROS": "SUBROS", "JAMNAAUTO": "JAMNAAUTO", "GABRIEL": "GABRIEL",
    "CRAFTSMAN": "CRAFTSMAN", "SAMVARDHANA": "MOTHERSON", "FIEM": "FIEM",
    "LUMAXIND": "LUMAXIND", "LUMAXTECH": "LUMAXTECH", "PRICOL": "PRICOL",
    "HARRMALAYA": "HARRMALAYA", "MUNJALSHOW": "MUNJALSHOW",
    "RICOAUTO": "RICOAUTO", "SONASTEER": "SONASTEER", "SANSERA": "SANSERA",
    "MSUMI": "MOTHERSON", "MMFORGING": "MMFORGING", "RAMKRISHNA": "RAMKRISHNA",
    "CRAFTSMAN": "CRAFTSMAN", "AIAENG": "AIAENG", "GRINDWELL": "GRINDWELL",
    "CARBORUNIV": "CARBORUNIV", "WENDT": "WENDT", "SANDHAR": "SANDHAR",
    "JKTYRE": "JKTYRE", "APOLLOTYRE": "APOLLOTYRE", "MRF": "MRF",
    "CEATLTD": "CEATLTD", "BALKRISIND": "BALKRISIND", "GOODYEAR": "GOODYEAR",
    "TVSSRICHAK": "TVSSRICHAK", "FALCON": "FALCON", "SPEED": "SPEED",
    "MUNJALSHOW": "MUNJALSHOW", "ALICON": "ALICON", "CRAFTSMAN": "CRAFTSMAN",
    "BHARATFORG": "BHARATFORG", "RAMKRISHNA": "RAMKRISHNA",
    "MAHINDCIE": "MAHINDCIE", "CIEINDIA": "CIEINDIA", "SUNDRMFAST": "SUNDRMFAST",
    "SUNDARMFIN": "SUNDARMFIN", "SUNDARMHLD": "SUNDARMHLD",
    "TVSMOTOR": "TVSMOTOR", "BAJAJ-AUTO": "BAJAJ-AUTO", "HEROMOTOCO": "HEROMOTOCO",
    "EICHERMOT": "EICHERMOT", "ASHOKLEY": "ASHOKLEY", "ESCORTS": "ESCORTS",
    "ESCORTS": "ESCORTS", "FORCEMOT": "FORCEMOT", "SMLISUZU": "SMLISUZU",
    "ATUL": "ATUL", "VSTTILLERS": "VSTTILLERS", "SWARAJENG": "SWARAJENG",
    "OLAELEC": "OLAELEC", "ATHERENERG": "ATHERENERG", "GREAVESCOT": "GREAVESCOT",
    "MARUTI": "MARUTI", "M&M": "M&M", "TATAMOTORS": "TMPV",
    "HYUNDAI": "HYUNDAI", "OLECTRA": "OLECTRA", "JBM": "JBM",
    "JBM": "JBM", "PMI": "PMI", "PMI": "PMI",
    "AMARAJABAT": "ARE&M", "ANGELBRKG": "ANGELONE", "BURGERKING": "RBA",
    "HBLPOWER": "HBLENGINE", "DAAWAT": "LTFOODS", "PHILIPCARB": "PCBL",
    "PEL": "PIRAMALFIN", "DHANI": "DHANISERVICES", "CENTURYTEX": "ABREL",
    "IDFC": "IDFCFIRSTB", "TATASTLBSL": "TATASTEEL", "TV18BRDCST": "NETWORK18",
}
# keep only genuine renames (old != new) to avoid noise
RENAMES = {k: v for k, v in RENAMES.items() if k != v}


ETF_PATTERNS = ("BEES", "IETF", "ETF", "LIQUID", "GOLD", "SILVER", "NIFTY",
                "BANKNIFTY", "MIDCAP", "SMALLCAP", "NV20", "NEXT50", "PSUBANK",
                "SETF", "MON100", "MAFANG", "CPSE", "BHARAT22", "ICICIB22",
                "GROWW", "ADD", "CASE", "ICICILIQ", "LIQ")


def etf_symbols() -> set:
    """ETFs/index funds are not stocks: excluded from U-300T eligibility.

    Identified from the dataset symbol master (name contains 'ETF') plus
    ticker patterns for delisted ETFs absent from the master.
    """
    out = set()
    p = Path("/tmp/algotrade/data/intraday/symbols.csv")
    if p.exists():
        s = pd.read_csv(p)
        named = s[s["name"].fillna("").str.contains("ETF", case=False)]
        out |= set(named["symbol"])
    return out


def is_etf(sym: str, named: set) -> bool:
    return sym in named or any(pat in sym for pat in ETF_PATTERNS)


def main() -> int:
    b = pd.read_parquet(OUT / "bhav_eq.parquet")
    named_etfs = etf_symbols()
    b = b[~b["symbol"].map(lambda s: is_etf(s, named_etfs))]
    print("ETF rows excluded; symbols left:", b["symbol"].nunique())
    b["key"] = b["symbol"].replace(RENAMES)
    # chain renames (MINDTREE->LTIM->LTM)
    for _ in range(3):
        b["key"] = b["key"].replace(RENAMES)
    sessions = sorted(b["date"].unique())

    def last_td(y, m):
        cand = [s for s in sessions if s.year == y and s.month == m]
        return max(cand) if cand else None

    reviews = []
    for y in range(2021, 2027):
        for cm, em in [(1, 3), (7, 9)]:
            cutoff = pd.Timestamp(y, cm, 31)
            eff = last_td(y, em)
            if eff is not None:
                reviews.append((cutoff, eff))
    first_seen = b.groupby("key")["date"].min()
    members, kept = [], []
    for cutoff, eff in reviews:
        win_start = cutoff - pd.DateOffset(months=6)
        w = b[(b["date"] > win_start) & (b["date"] <= cutoff)]
        nsess = w["date"].nunique()
        if nsess < 100:
            print("drop review", cutoff.date(), "window sessions", nsess)
            continue
        kept.append((cutoff, eff, nsess))
    for i, (cutoff, eff, nsess) in enumerate(kept):
        nxt = kept[i + 1][1] if i + 1 < len(kept) else pd.Timestamp("2026-12-01")
        win_start = cutoff - pd.DateOffset(months=6)
        w = b[(b["date"] > win_start) & (b["date"] <= cutoff)]
        g = w.groupby("key").agg(avg_turnover=("turnover", "mean"),
                                 n_days=("date", "nunique"),
                                 symbol=("symbol", "last")).reset_index()
        g["coverage"] = g["n_days"] / nsess
        g["listed_days"] = (cutoff - g["key"].map(first_seen)).dt.days
        elig = g[(g["coverage"] >= 0.90) & (g["listed_days"] >= 30)]
        elig = elig.sort_values("avg_turnover", ascending=False).head(800)
        top = elig.head(300).copy()
        top["rank"] = range(1, len(top) + 1)
        for _, r in top.iterrows():
            members.append({"key": r["key"], "symbol": r["key"],
                            "symbol_at_review": r["symbol"],
                            "effective": eff, "until": nxt,
                            "rank": int(r["rank"]),
                            "avg_turnover": float(r["avg_turnover"]),
                            "cutoff": cutoff})
        print(f"cutoff {cutoff.date()} eff {eff.date()}: elig={len(elig)} members={len(top)}")
    mem = pd.DataFrame(members)
    mem.to_parquet(OUT / "u300t_membership.parquet")
    ever = sorted(mem["symbol"].unique())
    (OUT / "ever_members.json").write_text(json.dumps(
        {"symbols": ever, "reviews": [[str(c.date()), str(e.date())] for c, e, _ in kept]},
        indent=1))
    print("ever-member symbols:", len(ever))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
