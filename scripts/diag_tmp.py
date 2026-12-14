from pokeradar.db import connect
c = connect("data/pokeradar.db")
for code, typ in (("liverpool", "RESTOCK"), ("colecciona", "DEAL"), ("mexplay", "DEAL")):
    print(f"== {code} {typ} (3 días) ==")
    for r in c.execute("""SELECT l.title, COUNT(*), MIN(a.timestamp), MAX(a.timestamp) FROM alerts a JOIN stores s ON s.id=a.store_id
      JOIN listings l ON l.id=a.listing_id WHERE s.code=? AND a.alert_type=? AND a.timestamp>datetime('now','-3 days')
      GROUP BY l.id ORDER BY 2 DESC LIMIT 8""", (code, typ)):
        print(tuple(r))
