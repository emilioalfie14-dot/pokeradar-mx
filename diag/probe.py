import httpx, re, json
c = httpx.Client(headers={"User-Agent": "PokeRadarMX/0.1 (monitor personal de inventario)", "Accept-Language": "es-MX,es;q=0.9"}, timeout=25, follow_redirects=True)
def get(u, **kw):
    try:
        r = c.get(u, **kw); print(f"\n=== {u} -> {r.status_code} {r.headers.get('content-type')} len={len(r.text)}"); return r
    except Exception as e:
        print(f"\n=== {u} ERROR {e}"); return None
# Juguetron variants
for q in ["pokemon tcg", "pokemon", "pokémon"]:
    r = get("https://www.juguetron.mx/api/catalog_system/pub/products/search", params={"ft": q, "_from": 0, "_to": 49})
    if r is not None:
        print("resources:", r.headers.get("resources"), r.text[:150])
r = get("https://www.juguetron.mx/api/catalog_system/pub/products/search", params={"ft": "pokemon", "_from": 50, "_to": 99})
if r is not None: print("resources:", r.headers.get("resources"))
r = get("https://www.juguetron.mx/api/catalog_system/pub/products/search", params={"ft": "pokemon", "_from": 0, "_to": 49})
if r is not None and r.status_code < 300:
    for p in r.json():
        it = p["items"][0]; s = it["sellers"][0]
        print("-", p["productName"], "| brand", p.get("brand"), "| seller", s.get("sellerId"), s.get("sellerName"), "| price", s["commertialOffer"].get("Price"), "| qty", s["commertialOffer"].get("AvailableQuantity"))
# Liverpool category page RSC
r = get("https://www.liverpool.com.mx/tienda/Pokemon/catst16762453")
if r is not None:
    t = r.text
    for m in list(re.finditer(r"(?i)pok[eé]mon", t))[:0]: pass
    keys = sorted(set(re.findall(r'\\?"([a-zA-Z_]{4,30})\\?":', t)))
    print("KEYS:", [k for k in keys if re.search(r"(?i)price|sku|product|stock|avail|seller|name|url|marketplace|display|record", k)][:120])
    for m in list(re.finditer(r"(?i)pok[eé]mon[^<]{0,40}(tcg|booster|elite|coleccion|cartas)", t))[:4]:
        print("CTX:", t[max(0,m.start()-500):m.start()+700].replace("\\\"", '"')[:1200], "\n---")
r = get("https://www.liverpool.com.mx/sitemap/jugueteria.xml")
if r is not None: print(r.text[:500]); print("pokemon urls:", re.findall(r"<loc>([^<]*pokemon[^<]*)</loc>", r.text, re.I)[:10])
# Costco OCC
r = get("https://www.costco.com.mx/search?text=pokemon")
if r is not None:
    print("occ hints:", set(re.findall(r'(?i)(baseSite[^,]{0,80}|occBaseUrl[^,]{0,80}|/rest/v2/[a-z0-9_-]+)', r.text))  )
for site in ["mexico", "costcomx", "costco-mx", "mx"]:
    r = get(f"https://www.costco.com.mx/rest/v2/{site}/products/search", params={"query": "pokemon", "pageSize": 5, "fields": "FULL"})
    if r is not None: print(r.text[:400])
