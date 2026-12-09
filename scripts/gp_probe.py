"""Diagnóstico temporal: ¿de dónde saca Gameplanet la disponibilidad en línea? (respeta robots.txt)"""
import re, sys
from pokeradar.http import SafeClient
c = SafeClient("PokeRadarMX/0.1 (monitor personal de inventario)", ["gameplanet.com"])
url = sys.argv[1]
print("robots gx:", c.allowed_by_robots("https://gx.gameplanet.com/store/products"))
for host in ("https://gameplanet.com", "https://gx.gameplanet.com"):
    try:
        r = c.get(host + "/robots.txt", check_robots=False); print("==", host, r.status_code); print(r.text[:1500])
    except Exception as e: print(host, e)
html = c.get(url).text
srcs = list(dict.fromkeys(re.findall(r'(?:src|href)="([^"]*/_next/static/[^"]+?\.js)[^"]*"', html)))
print(re.findall(r'<script[^>]*src="[^"]*"', html)[:5])
print("chunks:", len(srcs))
pat = re.compile(r"disponibilidad|inventar|existenc|gx\.gameplanet|/api/[A-Za-z0-9/_\-\[\]]+|/store/[A-Za-z0-9/_\-]+|sucursal|stock", re.I)
for s in srcs:
    try:
        js = c.get(s if s.startswith("http") else "https://gameplanet.com" + s).text
    except Exception as e:
        print("skip", s, e); continue
    hits = list(pat.finditer(js))
    if not hits: continue
    print("\n### chunk", s, len(js), "hits", len(hits))
    shown = set()
    for m in hits[:60]:
        frag = js[max(0, m.start()-160): m.end()+200].replace("\n", " ")
        key = frag[150:200]
        if key in shown: continue
        shown.add(key); print("  …" + frag + "…")
