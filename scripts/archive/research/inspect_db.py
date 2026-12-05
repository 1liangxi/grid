import sqlite3
from pathlib import Path

db = Path("data/market.db")
con = sqlite3.connect(db)
tabs = [r[0] for r in con.execute("select name from sqlite_master where type='table' order by name")]
print("tables:", tabs)
for t in tabs:
    cols = [r[1] for r in con.execute(f"pragma table_info({t})")]
    print("\n", t, "cols:", cols)
    for idx in con.execute("select name, sql from sqlite_master where type='index' and tbl_name=?", (t,)):
        print(" idx:", idx)
