import httpx, re, gzip
from bs4 import BeautifulSoup
UA = "PokeRadarMX/0.1 (monitor personal de inventario)"
c = httpx.Client(headers={"User-Agent": UA, "Accept-Language": "es-MX,es;q=0.9"}, timeout=30, follow_redirects=True)
t = c.get("https://www.soriana.com/buscar?q=pokemon+tcg").text
s = BeautifulSoup(t, "html.parser")
tiles = s.select("[data-pid]")
print("SORIANA tiles:", len(tiles))
if tiles:
    print(str(tiles[0])[:3500])
print("vendido por:", re.findall(r"(?i)vendido por[^<]{0,60}", t)[:5])
print("total:", re.findall(r"(?i)(\d+)\s+resultados", t)[:3])
# Sam's: sitemap & category search
idx = c.get("https://www.sams.com.mx/siteindex.xml").text
print("\nSAMS index:", re.findall(r"<loc>([^<]+)</loc>", idx)[:20])
for loc in re.findall(r"<loc>([^<]+)</loc>", idx)[:20]:
    if "categ" in loc.lower() or "browse" in loc.lower() or "cat" in loc.lower():
        r = c.get(loc); body = r.content
        if loc.endswith(".gz"): body = gzip.decompress(body)
        txt = body.decode("utf-8", "ignore")
        hits = [u for u in re.findall(r"<loc>([^<]+)</loc>", txt) if re.search(r"(?i)pokemon|cartas|coleccionab|tcg", u)]
        print(loc, "->", len(txt), hits[:15])
for u in ["https://www.sams.com.mx/browse/jugueteria/cartas-coleccionables", "https://www.sams.com.mx/c/jugueteria"]:
    r = c.get(u); print(u, r.status_code, r.url, "pokemon", r.text.lower().count("pokemon"))
