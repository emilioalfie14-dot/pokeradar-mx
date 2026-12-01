import httpx, re
c = httpx.Client(headers={"User-Agent": "PokeRadarMX/0.1 (monitor personal de inventario)", "Accept-Language": "es-MX"}, timeout=25, follow_redirects=True)
for u in ["https://www.mercadolibre.com.mx/robots.txt", "https://listado.mercadolibre.com.mx/robots.txt"]:
    r = c.get(u); print(f"\n=== {u} {r.status_code}")
    txt = r.text
    m = re.search(r"(?is)user-agent:\s*\*\s*\n(.*?)(?:\n\s*\n|\Z)", txt)
    print("BLOCK *:", (m.group(1) if m else txt[:1500])[:1500])
for u in ["https://www.mercadolibre.com.mx/tienda/pokemon", "https://listado.mercadolibre.com.mx/_Tienda_pokemon",
          "https://listado.mercadolibre.com.mx/pokemon-tcg_Tienda_pokemon"]:
    try:
        r = c.get(u); t = r.text
        print(f"\n=== {u} -> {r.status_code} final={r.url} len={len(t)} official_store={set(re.findall(r'official_store_id.{0,4}?(\\d{2,6})', t))}")
        print("titles:", re.findall(r'"title":"([^"]{10,90})"', t)[:8])
    except Exception as e:
        print(u, "ERR", e)
