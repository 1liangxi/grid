import json
import requests

url = "https://api.dexpaprika.com/networks/solana/pools/search"
params = {
    "limit": 100,
    "sort": "desc",
    "order_by": "volume_usd_24h",
}
r = requests.get(url, params=params, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
d = r.json()
pools = d.get("results", [])
sol = "So11111111111111111111111111111111111111112"
usdc = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
sel = []
for p in pools:
    ids = {t.get("id") for t in p.get("tokens", [])}
    if sol in ids and usdc in ids:
        sel.append(p)
print("total", len(pools), "sol_usdc", len(sel))
for p in sel[:30]:
    print(
        p["id"],
        p["dex_name"],
        round(p.get("volume_usd_24h") or 0, 2),
        round(p.get("liquidity_usd") or 0, 2),
        [t.get("id") for t in p.get("tokens", [])],
    )
