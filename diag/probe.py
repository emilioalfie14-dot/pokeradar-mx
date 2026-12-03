import httpx, sys
sys.path.insert(0, ".")
from pokeradar.settings import load_settings
from pokeradar.http import SafeClient
from pokeradar.monitors.stores import ShopifyMonitor
s = load_settings()
cl = SafeClient(s.user_agent, s.allowed_domains)
class Ctx:
    def log(self, *a): print(*a)
m = ShopifyMonitor("kantocards", s.stores["kantocards"], cl, Ctx())
res = m.run()
for o in res.observations: print("OBS", o.availability, o.price, "|", o.title[:90])
print("TOTAL", len(res.observations))
c = httpx.Client(headers={"User-Agent": "x"}, timeout=30)
for h in ["etbs", "booster-bundle"]:
    j = c.get(f"https://kantocards.com/collections/{h}/products.json").json()["products"]
    print("RAW", h, [p["title"][:60] for p in j[:6]])
