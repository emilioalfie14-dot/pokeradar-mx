import httpx, sys
sys.path.insert(0, ".")
from pokeradar.monitors.retailers import extract_records
from pokeradar.classify import is_pokemon_tcg
c = httpx.Client(headers={"User-Agent": "PokeRadarMX/0.1"}, timeout=25, follow_redirects=True)
recs, total = extract_records(c.get("https://www.liverpool.com.mx/tienda", params={"s": "pokemon elite trainer"}).text)
for r in recs[:40]:
    print(is_pokemon_tcg(f"{r.get('title')} {r.get('brand')}"), "|", r.get("title"), "|", r.get("brand"), "|", r.get("seller"), "|", r.get("featureFlags", {}).get("isMarketPlace"))
