"""Temporal: ¿cómo obtener precios en MXN de Mexplay (Shopify)?"""
from pokeradar.http import SafeClient
c = SafeClient("PokeRadarMX/0.1 (monitor personal de inventario)", ["mexplay.com"])
u = "https://www.mexplay.com/collections/pkm-sellado/products.json?limit=3"
for h in (None, {"Cookie": "cart_currency=MXN; localization=MX"}):
    r = c.get(u, headers=h); p = r.json()["products"][0]
    print(h, p["handle"], p["variants"][0]["price"])
    for v in ("", "?currency=MXN"):
        r2 = c.get(f"https://www.mexplay.com/products/{p['handle']}.js{v}", headers=h)
        print("  .js", v, r2.status_code, r2.json().get("price") if r2.status_code == 200 else r2.text[:100])
for path in ("/es-mx/collections/pkm-sellado/products.json?limit=3", "/en-mx/collections/pkm-sellado/products.json?limit=3"):
    try:
        r = c.get("https://www.mexplay.com" + path); print(path, r.status_code, r.json()["products"][0]["variants"][0]["price"])
    except Exception as e: print(path, e)
r = c.get("https://www.mexplay.com/meta.json"); print(r.text[:300])
