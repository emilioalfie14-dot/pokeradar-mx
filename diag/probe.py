import httpx, re
c = httpx.Client(headers={"User-Agent": "PokeRadarMX/0.1 (monitor personal de inventario)", "Accept-Language": "es-MX"}, timeout=25, follow_redirects=True)
t = c.get("https://www.mercadolibre.com.mx/tienda/pokemon").text
i = t.find("official_store_id"); print("OSID ctx:", t[max(0,i-200):i+120])
ids = list(dict.fromkeys(re.findall(r"MLM-?\d{6,}", t)))
print("ids:", ids[:40])
j = t.find(ids[0]) if ids else -1
print("ctx first id:", t[max(0,j-1500):j+1500] if j>=0 else "")
