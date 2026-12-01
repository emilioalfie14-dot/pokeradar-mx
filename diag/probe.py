import httpx, re, sys
UA = "PokeRadarMX/0.1 (monitor personal de inventario)"
c = httpx.Client(headers={"User-Agent": UA, "Accept-Language": "es-MX,es;q=0.9"}, timeout=25, follow_redirects=True)
def show(url, n=400):
    try:
        r = c.get(url)
    except Exception as e:
        print(f"\n=== {url}\nERROR {e}"); return None
    t = r.text
    print(f"\n=== {url}\nstatus={r.status_code} final={r.url} type={r.headers.get('content-type')} len={len(t)}")
    print("server/powered:", r.headers.get("server"), r.headers.get("x-powered-by"), r.headers.get("x-vtex-cache-status"))
    print("ld+json:", t.count("application/ld+json"), "next_data:", "__NEXT_DATA__" in t, "pokemon hits:", t.lower().count("pokemon"))
    print("snippet:", re.sub(r"\s+", " ", t[:n]))
    return r
for site in ["https://www.juguetron.mx", "https://www.liverpool.com.mx", "https://www.costco.com.mx", "https://www.elpalaciodehierro.com"]:
    r = show(site + "/robots.txt", 200)
    if r is not None and r.status_code == 200:
        print("SITEMAPS:", re.findall(r"(?im)^sitemap:\s*(\S+)", r.text))
        print("DISALLOW:", re.findall(r"(?im)^disallow:\s*(\S+)", r.text)[:25])
show("https://www.juguetron.mx/", 300)
show("https://www.juguetron.mx/api/catalog_system/pub/products/search?ft=pokemon")
show("https://www.juguetron.mx/catalogsearch/result/?q=pokemon+tcg", 300)
show("https://www.juguetron.mx/search?q=pokemon", 300)
show("https://www.juguetron.mx/sitemap.xml", 600)
show("https://www.liverpool.com.mx/sitemap/sitemap.xml", 600)
show("https://www.liverpool.com.mx/tienda/Pokemon/catst16762453", 300)
show("https://www.costco.com.mx/sitemap.xml", 600)
show("https://www.costco.com.mx/search?text=pokemon", 300)
show("https://www.elpalaciodehierro.com/sitemap.xml", 600)
show("https://www.elpalaciodehierro.com/buscar?q=pokemon", 300)
