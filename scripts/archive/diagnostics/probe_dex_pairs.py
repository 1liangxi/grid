import requests


def top_pairs(network, base, quote, limit=100):
    url = f"https://api.dexpaprika.com/networks/{network}/pools/search"
    r = requests.get(
        url,
        params={"limit": limit, "sort": "desc", "order_by": "volume_usd_24h"},
        timeout=30,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    r.raise_for_status()
    pools = r.json().get("results", [])
    sel = []
    for p in pools:
        ids = {t.get("id") for t in p.get("tokens", [])}
        if base in ids and quote in ids:
            sel.append(p)
    return sel


targets = [
    (
        "solana",
        "So11111111111111111111111111111111111111112",
        "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
    ),
    (
        "ethereum",
        "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2",
        "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48",
    ),
]

for network, base, quote in targets:
    print("\n", network)
    for p in top_pairs(network, base, quote)[:10]:
        print(
            p["id"],
            p["dex_name"],
            round(p.get("volume_usd_24h") or 0, 0),
            round(p.get("liquidity_usd") or 0, 0),
        )
