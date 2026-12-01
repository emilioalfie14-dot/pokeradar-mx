import httpx, re, json
from urllib.robotparser import RobotFileParser
UA = "PokeRadarMX/0.1 (monitor personal de inventario)"
c = httpx.Client(headers={"User-Agent": UA, "Accept-Language": "es-MX"}, timeout=25, follow_redirects=True)
rob = c.get("https://www.mercadolibre.com.mx/robots.txt").text
print("lines with tienda:", [l for l in rob.splitlines() if "tienda" in l.lower()])
rp = RobotFileParser(); rp.parse(rob.splitlines())
for u in ["https://www.mercadolibre.com.mx/tienda/pokemon", "https://www.mercadolibre.com.mx/tienda/pokemon?page=2"]:
    print(u, "allowed:", rp.can_fetch(UA, u))
t = c.get("https://www.mercadolibre.com.mx/tienda/pokemon").text
print("len", len(t), "ld+json", t.count("ld+json"), "__PRELOADED", "__PRELOADED_STATE__" in t, "_n.ctx" in t)
for k in ["official_store_id", "officialStoreId", "permalink", "MLM"]:
    print(k, t.count(k))
print("item titles:", list(dict.fromkeys(re.findall(r'"(?:title|name)":"([^"]{12,100})"', t)))[:30])
print("prices:", re.findall(r'"(?:price|amount|value)":(\d{3,5})', t)[:20])
print("links:", list(dict.fromkeys(re.findall(r'https://(?:articulo|www)\.mercadolibre\.com\.mx/[^"\\]{10,120}', t)))[:12])
