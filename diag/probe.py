import httpx, re
from urllib.robotparser import RobotFileParser
UA = "PokeRadarMX/0.1 (monitor personal de inventario)"
c = httpx.Client(headers={"User-Agent": UA, "Accept-Language": "es-MX,es;q=0.9"}, timeout=30, follow_redirects=True)
for base, coll in [("https://themexcollector.com", "/collections/pokemon"), ("https://www.wunderbox.com.mx", "/"),
                   ("https://colecciona.mx", "/collections/pokemon"), ("https://kantocards.com", "/")]:
    print("\n==========", base)
    try:
        rb = c.get(base + "/robots.txt"); rp = RobotFileParser(); rp.parse(rb.text.splitlines())
        print("robots", rb.status_code, "shopify" if "Shopify" in rb.text else "", "| disallow sample:", re.findall(r"(?im)^disallow:\s*(\S+)", rb.text)[:12])
        for path in ["/products.json", coll + "/products.json" if coll != "/" else "/collections/all/products.json"]:
            u = base + path
            r = c.get(u, params={"limit": 250})
            ok = r.headers.get("content-type", "").startswith("application/json")
            n = len(r.json().get("products", [])) if ok else 0
            print(path, "robots_allowed:", rp.can_fetch(UA, u), "status", r.status_code, "json", ok, "products", n)
            if ok and n:
                ps = r.json()["products"]
                pk = [p for p in ps if "pok" in (p["title"] + p.get("vendor","") + " ".join(p.get("tags",[])) if isinstance(p.get("tags"), list) else p.get("tags","")).lower()]
                print(" pokemon-ish:", len(pk)); 
                for p in pk[:6]: print("  -", p["title"][:80], "|", p["variants"][0]["price"], "| avail", p["variants"][0].get("available"))
        h = c.get(base + coll)
        print("home", h.status_code, "server", h.headers.get("server"), "powered", h.headers.get("x-powered-by"), "shopify" if "cdn.shopify" in h.text else "", "woocommerce" if "woocommerce" in h.text.lower() else "", "vtex" if "vtex" in h.text.lower() else "", "tiendanube" if "tiendanube" in h.text.lower() or "nuvemshop" in h.text.lower() else "")
    except Exception as e:
        print("ERR", e)
