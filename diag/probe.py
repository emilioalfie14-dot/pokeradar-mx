import httpx
c = httpx.Client(headers={"User-Agent": "PokeRadarMX/0.1 (monitor personal de inventario)"}, timeout=30, follow_redirects=True)
cols = c.get("https://kantocards.com/collections.json", params={"limit": 250}).json().get("collections", [])
for x in cols:
    if any(k in (x["handle"] + x["title"]).lower() for k in ["pok", "sellad", "sealed", "etb", "booster", "caja", "producto"]):
        print(x["handle"], "|", x["title"], "|", x.get("products_count"))
print("total collections", len(cols))
