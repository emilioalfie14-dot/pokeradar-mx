import httpx, re, sys, gzip
sys.path.insert(0, ".")
from urllib.robotparser import RobotFileParser
from pokeradar.monitors.walmart import items_from_next_data
from pokeradar.monitors.base import extract_jsonld_products
UA = "PokeRadarMX/0.1 (monitor personal de inventario)"
c = httpx.Client(headers={"User-Agent": UA, "Accept-Language": "es-MX,es;q=0.9"}, timeout=60, follow_redirects=True)
rp = RobotFileParser(); rp.parse(c.get("https://www.sams.com.mx/robots.txt").text.splitlines())
idx = c.get("https://www.sams.com.mx/productSitemap.xml")
subs = re.findall(r"<loc>([^<]+)</loc>", idx.text)
print("product sitemap entries:", len(subs), subs[:3])
hits = []
for sm in subs[:40]:
    r = c.get(sm); body = r.content
    if sm.endswith(".gz"):
        try: body = gzip.decompress(body)
        except Exception: pass
    txt = body.decode("utf-8", "ignore")
    urls = re.findall(r"<loc>([^<]+)</loc>", txt)
    h = [u for u in urls if re.search(r"(?i)pokemon", u)]
    hits += h
    if not urls: print("sub", sm, r.status_code, txt[:200])
print("pokemon product urls:", len(hits)); print("\n".join(hits[:25]))
if hits:
    u = hits[0]; print("allowed:", rp.can_fetch(UA, u))
    r = c.get(u); it = items_from_next_data(r.text); ld = extract_jsonld_products(r.text)
    print("page", r.status_code, "items", len(it), "ld", len(ld), "captcha", "captcha" in r.text.lower()[:20000])
    if it: print({k: it[0].get(k) for k in ["name","sellerName","availabilityStatusV2","priceInfo","usItemId"]})
    if ld: print(str(ld[0])[:600])
