import httpx, re, sys
sys.path.insert(0, ".")
from urllib.robotparser import RobotFileParser
from pokeradar.monitors.retailers import extract_records
UA = "PokeRadarMX/0.1 (monitor personal de inventario)"
c = httpx.Client(headers={"User-Agent": UA, "Accept-Language": "es-MX,es;q=0.9"}, timeout=25, follow_redirects=True)
def info(u, n=300):
    try:
        r = c.get(u)
    except Exception as e:
        print(f"\n=== {u} ERR {e}"); return None
    t = r.text
    print(f"\n=== {u} -> {r.status_code} final={r.url} type={r.headers.get('content-type')} len={len(t)} server={r.headers.get('server')} powered={r.headers.get('x-powered-by')}")
    print("ld+json", t.count("ld+json"), "next_data", "__NEXT_DATA__" in t, "next_f", "self.__next_f" in t, "pokemon", t.lower().count("pokemon"), "captcha", "captcha" in t.lower(), "cf", "cf-chl" in t or "Just a moment" in t)
    print("snip:", re.sub(r"\s+", " ", t[:n]))
    return r
for site in ["https://www.soriana.com", "https://www.sams.com.mx"]:
    r = info(site + "/robots.txt", 100)
    if r is not None and r.status_code == 200:
        print("DISALLOW:", re.findall(r"(?im)^disallow:\s*(\S+)", r.text)[:30]); print("SITEMAPS:", re.findall(r"(?im)^sitemap:\s*(\S+)", r.text)[:5])
info("https://www.soriana.com/", 400)
info("https://www.soriana.com/buscar?q=pokemon")
info("https://www.soriana.com/search?q=pokemon")
info("https://www.soriana.com/api/catalog_system/pub/products/search?ft=pokemon")
info("https://www.sams.com.mx/", 400)
info("https://www.sams.com.mx/search?q=pokemon")
info("https://www.sams.com.mx/buscar?q=pokemon")
r = c.get("https://www.sams.com.mx/search?q=pokemon")
t = r.text
for k in ["sellerName", "availabilityStatus", "canonicalUrl", "usItemId", "skuId", "productName", "priceInfo", "isOutOfStock"]:
    print(k, t.count(k))
# Liverpool pagination
for u in ["https://www.liverpool.com.mx/tienda/page-2?s=pokemon+tcg", "https://www.liverpool.com.mx/tienda?s=pokemon+tcg&page=2"]:
    r = c.get(u); recs, total = extract_records(r.text)
    print(u, r.status_code, len(recs), total, [x.get("productId") for x in recs[:3]])
r = c.get("https://www.liverpool.com.mx/tienda?s=pokemon+tcg"); recs, total = extract_records(r.text)
print("page1", len(recs), total, [x.get("productId") for x in recs[:3]])
print("rec keys:", sorted(recs[0].keys()) if recs else None)
