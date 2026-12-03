import httpx, re, json
from urllib.robotparser import RobotFileParser
UA = "PokeRadarMX/0.1 (monitor personal de inventario)"
c = httpx.Client(headers={"User-Agent": UA, "Accept-Language": "es-MX,es;q=0.9"}, timeout=30, follow_redirects=True)
rp = RobotFileParser(); rp.parse(c.get("https://www.mercadolibre.com.mx/robots.txt").text.splitlines())
for u in ["https://www.mercadolibre.com.mx/pokemon-tcg-delta-reign-elite-trainer-box-es/p/MLM81453334?pdp_filters=item_id%3AMLM6320633582",
          "https://www.mercadolibre.com.mx/pokemon-tcg-build-battle-box-en-espanol-40-cartas/up/MLMU5253604449?pdp_filters=item_id%3AMLM6280372392"]:
    print("\n=== ML", u[:90], "allowed:", rp.can_fetch(UA, u))
    r = c.get(u); t = r.text
    print("status", r.status_code, "final", str(r.url)[:120], "len", len(t), "verif", "verify" in t.lower()[:3000] or "account-verification" in str(r.url))
    for pat in [r'"available_quantity":\s*\d+', r'"availability":"[^"]+"', r"Agotado|agotado|Sin stock|sin stock|No disponible|Publicación pausada|pausada|finalizada|Comprar ahora|Agregar al carrito|Últim[oa]s? disponible|disponibles?\)", r'"status":"[a-z_]+"', r'"(stock|quantity)[^"]*":[^,]{1,30}']:
        print(" ", pat[:40], "->", list(dict.fromkeys(re.findall(pat, t)))[:6])
for u in ["https://www.liverpool.com.mx/tienda/pdp/tcg-mega-evolution-pitch-black-elite-trainer-box/1200898989",
          "https://www.liverpool.com.mx/tienda/pdp/mega-greninja-ex-premium-collection-tcg-chaos-rising/1200326918"]:
    r = c.get(u); t = r.text.replace('\\"', '"')
    print("\n=== LIV", u[-40:], r.status_code, len(t))
    for pat in [r'"(?:isAvailable|available|inStock|hasStock|isOutOfStock|stockAvailable|onlineStock)[A-Za-z]*":\s*[a-z0-9"]+', r'"availability":"[^"]+"', r"Agotado|agotado|Sin existencias|sin existencias|No disponible|Agregar a mi bolsa|Comprar ahora", r'"(?:stock|inventory)[A-Za-z]*":\s*[^,]{1,20}']:
        print(" ", pat[:40], "->", list(dict.fromkeys(re.findall(pat, t)))[:8])
