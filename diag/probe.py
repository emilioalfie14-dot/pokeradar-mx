import httpx, re, sys
sys.path.insert(0, ".")
from bs4 import BeautifulSoup
from pokeradar.monitors.walmart import items_from_next_data
UA = "PokeRadarMX/0.1 (monitor personal de inventario)"
c = httpx.Client(headers={"User-Agent": UA, "Accept-Language": "es-MX,es;q=0.9"}, timeout=40, follow_redirects=True)
t = c.get("https://www.soriana.com/buscar", params={"q": "pokemon"}).text
s = BeautifulSoup(t, "html.parser")
tiles = s.select(".product-tile")
print("tiles", len(tiles))
for tl in tiles[:30]:
    a = tl.select_one("a[href$='.html']")
    pid = tl.get("data-pid") or (tl.select_one("[data-pid]") or {}).get("data-pid")
    name = tl.select_one("img[alt]")
    price = tl.select_one(".price, .sales, [class*=price]")
    btn = tl.select_one("button[class*=add-to-cart], button.add-to-cart")
    txt = re.sub(r"\s+", " ", tl.get_text(" "))
    print("-", pid, "|", name.get("alt") if name else None, "|", re.sub(r"\s+"," ",price.get_text(" "))[:40] if price else None,
          "| btn:", (btn.get("disabled") is not None) if btn else None, "|", re.findall(r"(?i)agotado|sin existencia|no disponible|vendido por \S+", txt)[:2])
pr = tiles[0].select_one("[class*=price]") if tiles else None
print("PRICE HTML:", str(pr)[:800] if pr else None)
u = "https://www.sams.com.mx/browse/exclusivo-online/juguetes/figuras-munecas-y-coleccionables/1770035_2100001_3020015"
r = c.get(u); items = items_from_next_data(r.text)
print("\nSAMS browse", r.status_code, "items", len(items), "pokemon", r.text.lower().count("pokemon"))
for it in items[:40]:
    if "pok" in (it.get("name") or "").lower():
        print("-", it.get("name"), "|", it.get("sellerName"), "|", (it.get("availabilityStatusV2") or {}).get("value"), "|", (it.get("priceInfo") or {}).get("linePrice"))
