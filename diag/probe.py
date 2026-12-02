import httpx, re, gzip
from bs4 import BeautifulSoup
UA = "PokeRadarMX/0.1 (monitor personal de inventario)"
c = httpx.Client(headers={"User-Agent": UA, "Accept-Language": "es-MX,es;q=0.9"}, timeout=40, follow_redirects=True)
for q in ["pokemon", "pokemon tcg"]:
    t = c.get("https://www.soriana.com/buscar", params={"q": q}).text
    s = BeautifulSoup(t, "html.parser")
    tiles = s.select(".product-tile, .product[data-pid], div.product")
    print("SORIANA", q, "tiles:", len(tiles), "count text:", re.findall(r'(?i)(\d+)\s*(?:resultados|productos)', t)[:4])
    names = [re.sub(r"\s+"," ",x.get_text(" "))[:80] for x in s.select(".product-tile .pdp-link a, .product-tile .link, a.product-tile__name, .tile-body a")][:12]
    print("names:", names)
if tiles:
    print(str(tiles[0])[:3000])
for sm in ["https://www.sams.com.mx/finelineSitemap.xml", "https://www.sams.com.mx/familySitemap.xml", "https://www.sams.com.mx/departmentSitemap.xml"]:
    r = c.get(sm); txt = r.text
    subs = re.findall(r"<loc>([^<]+)</loc>", txt)
    hits = [u for u in subs if re.search(r"(?i)pokemon|carta|coleccion|tcg|juego-de-mesa|jugueteria", u)]
    print("\n", sm, r.status_code, len(subs), hits[:20])
