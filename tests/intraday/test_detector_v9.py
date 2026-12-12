import os, sys
if not os.path.isdir('reports/intraday/verify-data'):
    print('verify data not in repo; skipping'); sys.exit(0)
from algotrade.intraday.detector_v9 import detect, load_upstox

def key(d): return (d["candle_start"],d["direction"],d["cls"],round(d["zone_top"],2),round(d["zone_bottom"],2))

for sym in ["LENSKART","JINDALSTEL","SWIGGY","OLAELEC"]:
    daily,bars=load_upstox(sym,base="reports/intraday/verify-data")
    full={key(d) for d in detect(sym,daily,bars)}
    for cut in [len(bars)//3, len(bars)//2, 3*len(bars)//4, len(bars)-25]:
        trunc={key(d) for d in detect(sym,daily,bars[:cut])}
        cutoff=bars[cut-1]["ts"]
        expected={k for k in full if k[0]<=cutoff}
        # detections in truncated run must be subset of full; full detections
        # at/before cutoff must appear in truncated run (no look-ahead, no
        # disappearance). Allow zone-identity differences none.
        assert trunc<=full, (sym,cut,"truncated invented",trunc-full)
        assert expected<=trunc, (sym,cut,"full used future",expected-trunc)
    print(sym,"truncation OK, full detections:",len(full))

# pre-committed labels
daily,bars=load_upstox("SWIGGY",base="reports/intraday/verify-data")
dets=detect("SWIGGY",daily,bars)
assert any(d["candle_start"].startswith("2026-12-11T10:00") and d["cls"]=="transition-5A" for d in dets)
assert not any(d["candle_start"].startswith("2026-12-11T09:45") for d in dets)
for sym,day in [("LENSKART","2026-11-19"),("OLAELEC","2026-12-04")]:
    daily,bars=load_upstox(sym,base="reports/intraday/verify-data")
    assert not [d for d in detect(sym,daily,bars) if d["candle_start"][:10]==day], sym
daily,bars=load_upstox("JINDALSTEL",base="reports/intraday/verify-data")
assert not [d for d in detect("JINDALSTEL",daily,bars) if d["candle_start"][:10] in("2026-11-23","2026-11-26")]
print("pre-committed labels OK")
