import requests

ids = [
    "Czfq3xZZDmsdGdUyrNLtRhGc47cXcZtLG4crryfu44zE",
    "5rCf1DM8LjKTw4YqhnoLcngyZYeNnQqztScTogYHAS6",
    "3ucNos4NbumPLZNWztqGHNFFgkHeRMBQAVemeeomsUxv",
    "HTvjzsfX3yU6BUodCjZ5vZkUrAxMDTrBs3CJaq43ashR",
]
start = "2025-08-15"
for pid in ids:
    u = f"https://api.dexpaprika.com/networks/solana/pools/{pid}/ohlcv"
    r = requests.get(
        u,
        params={"start": start, "interval": "24h", "limit": 366},
        timeout=30,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    print(pid, r.status_code)
    if r.status_code == 200:
        arr = r.json()
        print("n", len(arr), "first", arr[:1], "last", arr[-1:] if arr else None)
    else:
        print(r.text[:300])
