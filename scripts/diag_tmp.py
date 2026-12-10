"""Diagnóstico temporal (se borra después)."""
import re
from pokeradar.settings import load_settings
from pokeradar.db import connect
from pokeradar.http import SafeClient
from pokeradar import present

s = load_settings()
conn = connect("data/pokeradar.db")
print("== listados por tienda revendedor ==")
for r in conn.execute("""SELECT s.code, l.availability, COUNT(*) n FROM listings l JOIN stores s ON s.id=l.store_id
                         WHERE s.code IN ('mexplay','colecciona','kantocards') GROUP BY 1,2"""):
    print(tuple(r))
print("== white flare en revendedores ==")
for r in conn.execute("""SELECT s.code, l.title, l.price, l.availability, l.seller_type FROM listings l JOIN stores s ON s.id=l.store_id
                         WHERE lower(l.title) LIKE '%white flare%' OR lower(l.title) LIKE '%llama blanca%'"""):
    print(tuple(r))
print("== grupos LOS QUIERO en revendedores ==")
for name, items in present.wanted_reseller_listings(conn, s):
    print(name, [(d["store_name"], d["price"], d["availability"]) for d in items])
html = present.render_site(conn, s)
print("seccion presente:", "LOS QUIERO en revendedores" in html, "| items ref:", html.count('item ref'), html.count('deal ref'))

print("== gameplanet: listados en página ==")
gp = conn.execute("""SELECT l.url, l.title, l.price, l.availability FROM listings l JOIN stores s ON s.id=l.store_id
                     WHERE s.code='gameplanet' AND l.availability!='removed' ORDER BY l.availability LIMIT 40""").fetchall()
for r in gp:
    print(tuple(r))
c = SafeClient(s.user_agent, s.allowed_domains)
pat = re.compile(r"(vendid[oa] por|vendedor|seller|marketplace|vendor|merchant|tienda oficial|enviado por)", re.I)
for r in gp[:12]:
    try:
        h = c.get(r["url"]).text
    except Exception as e:
        print("ERR", r["url"], e); continue
    hits = []
    for m in pat.finditer(h):
        ctx = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h[max(0, m.start()-120):m.end()+160]))
        hits.append(ctx)
    print("\n###", r["url"])
    for x in list(dict.fromkeys(hits))[:8]:
        print("  ·", x[:300])
