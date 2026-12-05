import requests

urls = [
    "https://api.llama.fi/overview/dexs?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true",
    "https://api.llama.fi/overview/dexs/solana?excludeTotalDataChart=false&excludeTotalDataChartBreakdown=false",
    "https://api.llama.fi/overview/dexs/ethereum?excludeTotalDataChart=false&excludeTotalDataChartBreakdown=false",
]

for u in urls:
    r = requests.get(u, timeout=30)
    print("\nURL", u)
    print("status", r.status_code)
    print(r.text[:1000])
