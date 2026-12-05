import requests

for chain in ("Ethereum", "Solana"):
    for endpoint in ("fees", "revenue"):
        u = f"https://api.llama.fi/overview/{endpoint}/{chain}"
        r = requests.get(
            u,
            params={"excludeTotalDataChart": "false", "excludeTotalDataChartBreakdown": "true"},
            timeout=60,
        )
        print(chain, endpoint, r.status_code, r.text[:300])
