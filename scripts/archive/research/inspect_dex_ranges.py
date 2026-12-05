import sqlite3
from datetime import datetime, timezone

conn = sqlite3.connect("data/market.db")
for chain in ("Ethereum", "Solana"):
    row = conn.execute(
        "select count(*), min(ts_utc), max(ts_utc) from chain_dex_volume where chain=?",
        (chain,),
    ).fetchone()
    print(
        chain,
        row[0],
        datetime.fromtimestamp(row[1] / 1000, tz=timezone.utc),
        datetime.fromtimestamp(row[2] / 1000, tz=timezone.utc),
    )
conn.close()
