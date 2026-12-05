import requests

urls = [
    "https://api.dexpaprika.com/networks/solana/pools?limit=3&sort=desc&orderBy=volume_usd",
    "https://api.dexpaprika.com/networks/solana/dexes",
]
for u in urls:
    r = requests.get(u, timeout=25)
    print("URL", u)
    print("status", r.status_code)
    print(r.text[:1200])
    print()
