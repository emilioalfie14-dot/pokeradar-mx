import httpx, re, json
c = httpx.Client(headers={"User-Agent": "PokeRadarMX/0.1 (monitor personal de inventario)", "Accept-Language": "es-MX,es;q=0.9"}, timeout=25, follow_redirects=True)
r = c.get("https://www.liverpool.com.mx/tienda", params={"s": "pokemon tcg"})
t = r.text.replace('\\"', '"').replace("\\\\", "\\")
i = t.find('"records"'); print("records at", i, re.findall(r'"totalRecordCount":(\d+)', t)[:3])
print(t[i:i+4000])
print("\nALL KEYS near records:", sorted(set(re.findall(r'"([a-zA-Z_]{3,40})":', t[i:i+60000])))[:200])
