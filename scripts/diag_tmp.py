from pokeradar.db import connect
c = connect("data/pokeradar.db")
print("== alertas chedraui ==")
for r in c.execute("""SELECT a.timestamp,a.alert_type,a.status,a.dedupe_key,l.title,l.availability,l.price,l.url FROM alerts a
  JOIN stores s ON s.id=a.store_id LEFT JOIN listings l ON l.id=a.listing_id WHERE s.code='chedraui' ORDER BY a.timestamp DESC LIMIT 40"""):
    print(tuple(r))
print("== listados chedraui ==")
for r in c.execute("""SELECT l.id,l.title,l.availability,l.price,l.pending_availability,l.pending_count,l.url FROM listings l
  JOIN stores s ON s.id=l.store_id WHERE s.code='chedraui'"""):
    print(tuple(r))
    for h in c.execute("SELECT price,timestamp FROM price_history WHERE listing_id=? ORDER BY timestamp DESC LIMIT 12", (r[0],)):
        print("   precio", tuple(h))
    for h in c.execute("SELECT availability,timestamp FROM stock_history WHERE listing_id=? ORDER BY timestamp DESC LIMIT 6", (r[0],)):
        print("   stock", tuple(h))
print("== alertas por tipo/tienda (3 dias) ==")
for r in c.execute("""SELECT s.code,a.alert_type,COUNT(*) FROM alerts a JOIN stores s ON s.id=a.store_id
  WHERE a.timestamp > datetime('now','-3 days') GROUP BY 1,2 ORDER BY 3 DESC LIMIT 25"""):
    print(tuple(r))
