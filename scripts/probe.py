"""Diagnóstico temporal (se borra después): Walmart categoría + tiendas candidatas. Respeta robots.txt."""
import re, json
from pokeradar.http import SafeClient
from pokeradar.monitors.walmart import items_from_next_data, obs_from_item
c = SafeClient("PokeRadarMX/0.1 (monitor personal de inventario)",
               ["walmart.com.mx","sanborns.com.mx","sears.com.mx","chedraui.com.mx","coppel.com","elektra.mx",
                "bodegaaurrera.com.mx","heb.com.mx","officedepot.com.mx","claroshop.com","mixup.com","pokemon-center.com.mx"])
print("=== WALMART categoría")
for pg in ("", "?page=2", "?page=3"):
    u = "https://www.walmart.com.mx/c/ftp/pokemon-tcg-tarjetas-coleccionables" + pg
    try:
        r = c.get(u); items = items_from_next_data(r.text)
        print(u, r.status_code, len(items))
        for it in items:
            o, why = obs_from_item("walmart", it)
            print("  ", why, "|", (o.availability if o else "-"), "|", it.get("usItemId") or it.get("id"), "|", (it.get("name") or "")[:90])
    except Exception as e: print(u, "ERR", e)
cands = {
 "sanborns": ["https://www.sanborns.com.mx/robots.txt","https://www.sanborns.com.mx/c/pokemon/tcg/","https://www.sanborns.com.mx/producto/990974/pokemon-tcg-30th-celebration-elite-trainer-box-ingles"],
 "sears": ["https://www.sears.com.mx/robots.txt","https://www.sears.com.mx/resultados/q=pokemon%20tcg/pagina=1"],
 "claroshop": ["https://www.claroshop.com/robots.txt"],
 "chedraui": ["https://www.chedraui.com.mx/robots.txt","https://www.chedraui.com.mx/api/catalog_system/pub/products/search?ft=pokemon&_from=0&_to=9"],
 "coppel": ["https://www.coppel.com/robots.txt"],
 "elektra": ["https://www.elektra.mx/robots.txt","https://www.elektra.mx/api/catalog_system/pub/products/search?ft=pokemon&_from=0&_to=9"],
 "bodegaaurrera": ["https://www.bodegaaurrera.com.mx/robots.txt"],
 "heb": ["https://www.heb.com.mx/robots.txt","https://www.heb.com.mx/api/catalog_system/pub/products/search?ft=pokemon&_from=0&_to=9"],
 "officedepot": ["https://www.officedepot.com.mx/robots.txt"],
 "mixup": ["https://www.mixup.com/robots.txt","https://www.mixup.com/api/catalog_system/pub/products/search?ft=pokemon&_from=0&_to=9"],
 "pokemon-center-mx": ["https://www.pokemon-center.com.mx/robots.txt"],
}
for name, urls in cands.items():
    print("\n=== ", name)
    for u in urls:
        try:
            r = c.get(u, check_robots=u.endswith("robots.txt") is False)
            t = r.text
            print(u, r.status_code, r.headers.get("content-type","")[:40], len(t))
            if u.endswith("robots.txt"):
                print("\n".join(l for l in t.splitlines() if re.match(r"(?i)(user-agent|disallow|crawl|sitemap)", l))[:1200])
            elif "/api/" in u and t.startswith("["):
                for p in json.loads(t)[:10]:
                    it = (p.get("items") or [{}])[0]; s = (it.get("sellers") or [{}])[0]
                    print("   ", p.get("productName","")[:80], "|", s.get("sellerName"), "|", s.get("commertialOffer",{}).get("AvailableQuantity"))
            else:
                gen = re.search(r'<meta name="generator" content="([^"]+)"', t)
                print("   generator:", gen.group(1) if gen else None, "| vtex:", "vtex" in t.lower(), "| next:", "__NEXT_DATA__" in t, "| jsonld:", "ld+json" in t)
                for m in re.finditer(r"(Vendido por[^<]{0,60}|Agotado|agregar a (?:mi )?(?:bolsa|carrito)[^<]{0,10})", t, re.I):
                    print("   ", m.group(0)[:80]); break
        except Exception as e:
            print(u, "ERR", type(e).__name__, str(e)[:150])
