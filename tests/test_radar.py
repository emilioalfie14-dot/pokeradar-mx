"""Pruebas end-to-end con respuestas simuladas (no tocan las tiendas reales)."""
import json

import httpx
import pytest

from pokeradar import classify
from pokeradar.http import DomainNotAllowed, RobotsDisallowed, SafeClient, SourceBlocked
from pokeradar.models import AVAILABLE, OUT_OF_STOCK, MonitorResult, Observation
from pokeradar.monitors.pokemon_news import PokemonNewsMonitor, expansion_from, release_date_from
from pokeradar.monitors.stores import SitemapJsonLdMonitor
from pokeradar.scheduler import Radar
from pokeradar.settings import load_settings

# ---------------------------------------------------------------- fixtures de red simulada
STATE = {"shopify": [], "robots": "User-agent: *\nDisallow: /checkout\n"}

PRESS_INDEX = """<html><body>
<div class="item"><span>19/11/2026</span><a href="/es-MX/releases/Mega-Evolucion-Z-Flowing-Fists">Los Pokémon Megaevolución Z debutan en la expansión Mega Evolution—Flowing Fists de JCC Pokémon</a></div>
<div class="item"><span>23/11/2026</span><a href="/es-MX/releases/Desfile-Macys">Pikachu y Eevee en el desfile de Macy's</a></div>
</body></html>"""
PRESS_RELEASE = """<html><body><h1>Los Pokémon Megaevolución Z debutan en la expansión Mega Evolution—Flowing Fists de JCC Pokémon</h1>
<p>La expansión estará disponible a partir del 22 de enero de 2027 en tiendas participantes. Incluye Elite Trainer Box,
Booster Bundle, Booster Display Box y blisters de tres sobres.</p></body></html>"""

LIVERPOOL_PDP = """<html><head><script type="application/ld+json">{"@context":"https://schema.org","@type":"Product",
"name":"Pokémon TCG Flowing Fists Elite Trainer Box","sku":"1150000001","gtin13":"0820650859465",
"offers":{"@type":"Offer","price":"1299.00","priceCurrency":"MXN","availability":"https://schema.org/InStock",
"seller":{"@type":"Organization","name":"Liverpool"}}}</script></head><body></body></html>"""


def shopify_product(pid, title, available, price):
    return {"id": pid, "title": title, "handle": f"p{pid}", "vendor": "Pokémon", "product_type": "Cartas",
            "images": [{"src": "https://cdn/x.jpg"}],
            "variants": [{"id": pid * 10, "title": "Default Title", "price": price, "available": available, "sku": f"S{pid}"}]}


def handler(request: httpx.Request) -> httpx.Response:
    u = str(request.url)
    if u.endswith("/robots.txt"):
        return httpx.Response(200, text=STATE["robots"])
    if "press.pokemon.com" in u and "/releases/" in u:
        return httpx.Response(200, text=PRESS_RELEASE, headers={"content-type": "text/html"})
    if "press.pokemon.com" in u:
        return httpx.Response(200, text=PRESS_INDEX, headers={"content-type": "text/html"})
    if "juguetibici.com/products.json" in u:
        page = request.url.params.get("page")
        return httpx.Response(200, json={"products": STATE["shopify"] if page == "1" else []})
    if "liverpool.com.mx/sitemap" in u:
        xml = ('<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
               '<url><loc>https://www.liverpool.com.mx/tienda/pdp/pokemon-tcg-flowing-fists-etb/1150000001</loc></url>'
               '<url><loc>https://www.liverpool.com.mx/tienda/pdp/sarten-teflon/999</loc></url></urlset>')
        return httpx.Response(200, text=xml, headers={"content-type": "application/xml"})
    if "liverpool.com.mx/tienda/pdp/pokemon" in u:
        return httpx.Response(200, text=LIVERPOOL_PDP, headers={"content-type": "text/html"})
    if "blocked.costco.com.mx" in u:
        return httpx.Response(403, text="Access Denied")
    return httpx.Response(404)


@pytest.fixture
def radar(tmp_path, monkeypatch):
    for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "SMTP_HOST"):
        monkeypatch.delenv(k, raising=False)
    s = load_settings(db_path=tmp_path / "t.db")
    for code in s.stores:
        s.stores[code]["enabled"] = code in ("pokemon_news", "juguetibici", "liverpool")
    STATE["shopify"] = []
    r = Radar(s, log=lambda *a: None, transport=httpx.MockTransport(handler))
    r.client.min_interval = 0
    r.client._robots.clear()
    return r


def alerts(r):
    return [a["alert_type"] for a in r.conn.execute("SELECT alert_type FROM alerts ORDER BY id")]


def run(r, code):
    return r.run_store(code, result=r._fetch(code))


# ---------------------------------------------------------------- clasificación
@pytest.mark.parametrize("title,cat,prio", [
    ("Pokémon TCG Ultra Premium Collection Charizard", "ultra_premium_collection", "P0"),
    ("Pokemon TCG Booster Bundle Prismatic Evolutions", "booster_bundle", "P1"),
    ("JCC Pokémon Caja de Entrenador Élite Destined Rivals", "elite_trainer_box", "P2"),
    ("Pokémon TCG 30th Anniversary Blister", "blister", "P3"),   # chico: aunque sea aniversario, no alerta
    ("Pokémon TCG 30th Celebration Espeon Ultra-Premium Collection", "ultra_premium_collection", "P0"),
    ("Pokémon TCG 30th Celebration Figure Collection Mewtwo", "collection_box", "P0"),
    ("JCC Pokémon Megaevolución Delta Reign Colección Blíster de 3 sobres", "blister", "P3"),
])
def test_priority(title, cat, prio):
    assert classify.category_of(title)[0] == cat
    assert classify.priority_of(title) == prio


def test_not_tcg():
    assert not classify.is_pokemon_tcg("Peluche Pokémon Pikachu 30 cm")
    assert not classify.is_pokemon_tcg("Nintendo Switch Pokémon Legends Z-A videojuego")
    assert classify.is_pokemon_tcg("Pokémon TCG: Elite Trainer Box Black Bolt")


def test_match_key_groups_same_product_but_not_lookalikes():
    exps = ["Mega Evolution", "Mega Evolution—Delta Reign", "Black Bolt", "White Flare"]
    a = classify.match_key("Pokémon TCG Mega Evolution—Delta Reign Elite Trainer Box", exps)
    b = classify.match_key("JCC Pokemon Delta Reign Elite Trainer Box (Inglés)", exps)
    c = classify.match_key("Pokémon TCG Delta Reign Booster Bundle", exps)
    d = classify.match_key("Pokémon TCG White Flare Elite Trainer Box", exps)
    assert a == b and a != c and a != d


def test_seller_grades():
    assert classify.grade_seller("first_party", {}, 1000)[0] == "B"
    assert classify.grade_seller("marketplace_seller", {"power_seller_status": "platinum", "transactions_completed": 5000}, 1000)[0] == "C"
    assert classify.grade_seller("marketplace_seller", {"transactions_completed": 2}, 1000)[0] == "E"
    assert classify.grade_seller("marketplace_seller", {}, 300, [1000, 1100, 1050])[0] == "E"   # precio sospechoso


# ---------------------------------------------------------------- seguridad
def test_whitelist_and_robots():
    c = SafeClient("UA", ["juguetibici.com", "costco.com.mx"], min_interval=0, transport=httpx.MockTransport(handler))
    with pytest.raises(DomainNotAllowed):
        c.get("https://juguetibici.com.fake-store.xyz/products.json")
    with pytest.raises(DomainNotAllowed):
        c.get("http://juguetibici.com/products.json")         # sin HTTPS
    with pytest.raises(RobotsDisallowed):
        c.get("https://juguetibici.com/checkout")
    with pytest.raises(SourceBlocked):
        c.get("https://blocked.costco.com.mx/x")


# ---------------------------------------------------------------- noticias oficiales
def test_news_parsing():
    assert expansion_from("debutan en la expansión Mega Evolution—Flowing Fists de JCC") == "Mega Evolution—Flowing Fists"
    assert release_date_from("La expansión estará disponible a partir del 22 de enero de 2027") == "2027-01-22"


def test_news_creates_announced_products_and_alerts(radar):
    run(radar, "pokemon_news")                       # bootstrap: guarda sin alertar
    assert alerts(radar) == []
    ann = radar.conn.execute("SELECT * FROM official_announcements").fetchall()
    assert len(ann) == 1                             # el desfile de Macy's se descarta (no es TCG)
    assert ann[0]["expansion"] == "Mega Evolution—Flowing Fists" and ann[0]["release_date"] == "2027-01-22"
    names = {r["name"] for r in radar.conn.execute("SELECT name FROM products WHERE status='announced'")}
    assert "Pokémon TCG Flowing Fists Elite Trainer Box" in names and "Pokémon TCG Flowing Fists Booster Bundle" in names
    assert "pokemon Flowing Fists" in radar.ctx.keywords()     # las tiendas empiezan a buscar la expansión


# ---------------------------------------------------------------- tienda Shopify: ciclo completo
def test_shopify_restock_cycle(radar):
    STATE["shopify"] = [shopify_product(1, "Pokémon TCG Black Bolt Elite Trainer Box", False, "1199.00"),
                        shopify_product(2, "Peluche Pokémon Snorlax", True, "499.00")]
    run(radar, "juguetibici")                                     # bootstrap
    assert radar.conn.execute("SELECT COUNT(*) FROM listings").fetchone()[0] == 1   # el peluche no entra
    assert alerts(radar) == []

    STATE["shopify"].append(shopify_product(3, "Pokémon TCG Ascended Heroes Booster Bundle", True, "899.00"))
    run(radar, "juguetibici")
    assert alerts(radar) == ["NEW_LISTING"]

    STATE["shopify"][0]["variants"][0]["available"] = True        # restock
    run(radar, "juguetibici")
    assert alerts(radar)[-1] == "RESTOCK"
    run(radar, "juguetibici")                                     # sin cambios => sin alerta repetida
    assert alerts(radar).count("RESTOCK") == 1

    # Falso positivo: un solo "agotado" no se confirma; con confirm_out_of_stock=2 se necesitan dos.
    STATE["shopify"][0]["variants"][0]["available"] = False
    run(radar, "juguetibici")
    av = radar.conn.execute("SELECT availability FROM listings WHERE external_id='1:10'").fetchone()[0]
    assert av == AVAILABLE
    STATE["shopify"][0]["variants"][0]["available"] = True
    run(radar, "juguetibici")
    assert alerts(radar).count("RESTOCK") == 1                    # el parpadeo no generó alerta

    # Precio objetivo + baja de precio
    radar.conn.execute("UPDATE products SET target_price=850 WHERE name LIKE '%Ascended Heroes%'")
    STATE["shopify"][2]["variants"][0]["price"] = "799.00"
    run(radar, "juguetibici")
    assert "PRICE_DROP" in alerts(radar) and "TARGET_PRICE" in alerts(radar)

    # Producto retirado del catálogo (Costco-style): 2 corridas completas sin verlo
    del STATE["shopify"][2]
    run(radar, "juguetibici"); run(radar, "juguetibici")
    av = radar.conn.execute("SELECT availability FROM listings WHERE external_id='3:30'").fetchone()[0]
    assert av == "removed"

    msg = radar.conn.execute("SELECT message FROM alerts WHERE alert_type='RESTOCK'").fetchone()[0]
    assert "RESTOCK" in msg and "Juguetibici" in msg and "Venta directa de Juguetibici" in msg and "Elite Trainer Box" in msg


def test_small_products_do_not_alert(radar):
    """Sobres sueltos y blisters (P3) se registran pero NO mandan alerta: solo cajas grandes/especiales."""
    STATE["shopify"] = [shopify_product(1, "Pokémon TCG Black Bolt Elite Trainer Box", True, "1199.00")]
    run(radar, "juguetibici")
    STATE["shopify"] += [shopify_product(7, "Pokémon TCG Sobre individual Black Bolt", True, "99.00"),
                         shopify_product(8, "Pokémon TCG Destined Rivals Booster Box", True, "3999.00")]
    run(radar, "juguetibici")
    msgs = [m[0] for m in radar.conn.execute("SELECT message FROM alerts")]
    assert len(msgs) == 1 and "Booster Box" in msgs[0]


def test_site_and_summary_render(radar):
    from pokeradar import present
    STATE["shopify"] = [shopify_product(1, "Pokémon TCG Black Bolt Elite Trainer Box", True, "1199.00")]
    run(radar, "juguetibici")
    html = present.render_site(radar.conn, radar.s)
    assert "Black Bolt Elite Trainer Box" in html and "Juguetibici" in html and "$1,199" in html
    summ = present.summary_html(radar.conn, "https://x.github.io/pokeradar-mx/")
    assert "Juguetibici" in summ and "Disponible ahora (1)" in summ


# ---------------------------------------------------------------- JSON-LD (para URLs vigiladas)
def test_jsonld_page_parse(radar):
    mon = SitemapJsonLdMonitor("liverpool", {"name": "Liverpool"}, radar.client, radar.ctx)
    obs = mon.parse_page(LIVERPOOL_PDP, "https://www.liverpool.com.mx/tienda/pdp/x/1150000001")
    assert obs.title == "Pokémon TCG Flowing Fists Elite Trainer Box" and obs.price == 1299.0
    assert obs.availability == AVAILABLE and obs.gtin == "0820650859465" and obs.seller_type == "first_party"


# ---------------------------------------------------------------- formatos reales de las tiendas (1-dic-2026)
def test_liverpool_records_only_sold_by_liverpool(radar):
    from pokeradar.monitors.retailers import LiverpoolMonitor, extract_records
    recs = [
        {"productId": "1201129512", "title": "Elite Trainer Box TCG Pitch Black", "brand": "POKÉMON",
         "priceInfo": {"salePrice": 1899, "promoPrice": {"price": 1899}}, "seller": ["Secret Rare Collectibles"]},
        {"productId": "1209999999", "title": "Pokémon TCG Ascended Heroes Booster Bundle", "brand": "POKÉMON",
         "priceInfo": {"salePrice": 899, "promoPrice": {"price": 849}}, "seller": ["toysrus", "liverpool"]},
        {"productId": "1205669881", "title": "Yu-Gi-Oh! TCG Token Box", "brand": "KONAMI", "seller": ["liverpool"]},
    ]
    payload = json.dumps('{"records":' + json.dumps(recs) + ',"pageInfo":{"totalRecordCount":3}}')
    html = f'<script>self.__next_f.push([1,{payload}])</script>'
    got, total = extract_records(html)
    assert len(got) == 3 and total == 3
    mon = LiverpoolMonitor("liverpool", {"name": "Liverpool"}, radar.client, radar.ctx)
    obs = [o for o in (mon.parse_record(r, "https://www.liverpool.com.mx") for r in got) if o]
    assert [(o.external_id, o.seller_type) for o in obs] == [("1201129512", "marketplace_seller"), ("1209999999", "first_party")]
    assert obs[1].price == 849


def test_costco_occ_parse(radar):
    from pokeradar.monitors.retailers import CostcoMonitor
    mon = CostcoMonitor("costco", {"name": "Costco"}, radar.client, radar.ctx)
    lego = {"code": "1939205", "name": "LEGO Pokémon, Pikachu y Poké Ball", "price": {"value": 3199.0},
            "stock": {"stockLevelStatus": "inStock"}, "url": "/x/p/1939205"}
    etb = {"code": "2000001", "name": "Pokémon TCG Elite Trainer Box Paquete 2 piezas", "price": {"value": 1899.0},
           "stock": {"stockLevelStatus": "outOfStock"}, "url": "/y/p/2000001"}
    assert mon.parse_product(lego, "https://www.costco.com.mx") is None          # LEGO no es TCG
    o = mon.parse_product(etb, "https://www.costco.com.mx")
    assert o.availability == OUT_OF_STOCK and o.price == 1899.0 and o.url.endswith("/p/2000001")


def test_juguetron_vtex_parse(radar):
    from pokeradar.monitors.retailers import VtexMonitor
    mon = VtexMonitor("juguetron", {"name": "Juguetron"}, radar.client, radar.ctx)
    def prod(pid, name, qty):
        return {"productId": pid, "productName": name, "brand": "Pokémon", "link": f"https://www.juguetron.mx/{pid}/p",
                "items": [{"itemId": "1", "sellers": [{"sellerId": "1", "sellerName": "legostoresmx", "sellerDefault": True,
                                                        "commertialOffer": {"Price": 559.0, "AvailableQuantity": qty}}]}]}
    seen = set()
    a = mon.parse_product(prod("14150", "Pokémon TCG: Mega Evolution - Ascended Heroes Booster Bundle en Español", 0), "", seen)
    b = mon.parse_product(prod("15742", "Pokémon TCG:Mega Evolution ME05-Pitch Black Elite Trainer Box en Inglés", 99999), "", seen)
    c = mon.parse_product(prod("4587", "Pokemon Rompecabezas Edición Especial", 10), "", seen)
    assert a[0].availability == OUT_OF_STOCK and b[0].availability == AVAILABLE and c == []
    assert b[0].seller == "Juguetron" and b[0].seller_type == "first_party"


def test_cross_store_comparison(radar):
    """El mismo producto en dos tiendas cae en el mismo registro de products (para el comparador)."""
    radar.engine.process("juguetibici", MonitorResult(observations=[Observation(
        "juguetibici", "a", "https://juguetibici.com/products/a", "Pokémon TCG Delta Reign Elite Trainer Box",
        AVAILABLE, 1199.0, seller_type="first_party")]))
    radar.engine.process("liverpool", MonitorResult(observations=[Observation(
        "liverpool", "b", "https://www.liverpool.com.mx/b", "JCC Pokémon Mega Evolution—Delta Reign Elite Trainer Box",
        OUT_OF_STOCK, 1299.0, seller_type="first_party")]))
    assert radar.conn.execute("SELECT COUNT(DISTINCT product_id) FROM listings").fetchone()[0] == 1


# ---------------------------------------------------------------- venta directa únicamente
WALMART_NEXT = {"props": {"pageProps": {"initialData": {"searchResult": {"itemStacks": [{"items": [
    {"usItemId": "100", "name": "Pokémon TCG Ascended Heroes Booster Bundle", "canonicalUrl": "/ip/pokemon-bb/100",
     "sellerName": "Walmart", "availabilityStatusV2": {"value": "IN_STOCK"}, "priceInfo": {"currentPrice": {"price": 899}}},
    {"usItemId": "101", "name": "Pokémon TCG Ascended Heroes Booster Bundle", "canonicalUrl": "/ip/pokemon-bb-rev/101",
     "sellerName": "Coleccionables El Primo", "availabilityStatusV2": {"value": "IN_STOCK"}, "priceInfo": {"currentPrice": {"price": 1899}}},
    {"usItemId": "102", "name": "Pokémon TCG Black Bolt Elite Trainer Box", "canonicalUrl": "/ip/pokemon-etb/102",
     "sellerName": "Walmart", "availabilityStatusV2": {"value": "OUT_OF_STOCK"}, "priceInfo": {"currentPrice": {"price": 1299}}},
    {"usItemId": "103", "name": "Peluche Pokémon Pikachu", "canonicalUrl": "/ip/peluche/103", "sellerName": "Walmart"},
]}]}}}}}
ML_ITEMS = {
    "MLM1": {"id": "MLM1", "title": "Pokémon TCG Ascended Heroes Elite Trainer Box", "price": 1399, "status": "active",
             "available_quantity": 5, "official_store_id": 4321, "seller_id": 9, "permalink": "https://articulo.mercadolibre.com.mx/MLM-1"},
    "MLM2": {"id": "MLM2", "title": "Pokémon TCG Ascended Heroes Elite Trainer Box", "price": 2500, "status": "active",
             "available_quantity": 2, "official_store_id": None, "seller_id": 8, "permalink": "https://articulo.mercadolibre.com.mx/MLM-2"},
}


def handler2(request: httpx.Request) -> httpx.Response:
    u = str(request.url)
    if u.endswith("/robots.txt"):
        return httpx.Response(200, text="User-agent: *\nDisallow: /search\n")
    if "walmart.com.mx/c/" in u:
        html = f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(WALMART_NEXT)}</script></html>'
        return httpx.Response(200, text=html, headers={"content-type": "text/html"})
    if "api.mercadolibre.com/sites/MLM/search" in u:
        return httpx.Response(200, json={"results": [{"id": "MLM1"}, {"id": "MLM2"}]})
    if "api.mercadolibre.com/items" in u:
        ids = request.url.params.get("ids", "").split(",")
        return httpx.Response(200, json=[{"code": 200, "body": ML_ITEMS[i]} for i in ids if i in ML_ITEMS])
    if "api.mercadolibre.com/users/" in u:
        return httpx.Response(200, json={"nickname": "POKEMON_OFICIAL"})
    return handler(request)


def test_walmart_only_sold_by_walmart(radar):
    radar.client._client._transport = httpx.MockTransport(handler2)
    radar.s.stores["walmart"]["enabled"] = True
    run(radar, "walmart")
    rows = {r["external_id"]: r for r in radar.conn.execute("SELECT * FROM listings")}
    assert set(rows) == {"100", "102"}                      # sin revendedor (101) ni peluche (103)
    assert rows["100"]["availability"] == AVAILABLE and rows["100"]["price"] == 899
    assert rows["102"]["availability"] == OUT_OF_STOCK


def test_mercadolibre_only_official_store(radar):
    import time as _t
    radar.client._client._transport = httpx.MockTransport(handler2)
    radar.s.stores["mercadolibre"] = dict(radar.s.stores["mercadolibre"], method="mercadolibre_api", only_official_store=True)
    radar.ctx.kv_set("ml_token", {"access_token": "x", "refresh_token": "y", "expires_at": _t.time() + 3600})
    with pytest.raises(RuntimeError):                       # sin tienda oficial fijada, no corre
        radar._fetch("mercadolibre")
    radar.ctx.kv_set("ml_official_store_ids", [4321])
    run(radar, "mercadolibre")
    rows = [r["external_id"] for r in radar.conn.execute("SELECT external_id FROM listings")]
    assert rows == ["MLM1"]                                 # el revendedor a $2,500 queda fuera
    grade = radar.conn.execute("SELECT seller_grade FROM listings").fetchone()[0]
    assert grade == "A"


def test_mercadolibre_official_store_page(radar):
    from pokeradar.monitors.ml_store import parse_store_page
    html = """<div class="andes-card poly-card poly-card--grid-card"><img class="poly-component__picture" src="https://http2.mlstatic.com/x.webp"/>
    <div class="poly-card__content"><a href="https://www.mercadolibre.com.mx/pokemon-tcg-etb/p/MLM73806093?pdp_filters=item_id%3AMLM3018016477#polycard_client=mshops&amp;wid=MLM3018016477&amp;sid=storefronts"
     class="poly-component__title">Pokemon Tcg: Mega Evolution Delta Reign Elite Trainer Box Inglés</a>
    <div class="poly-component__price"><div class="poly-price__current"><span class="andes-money-amount" aria-label="1,599 pesos mexicanos"></span></div></div></div></div>
    <div class="andes-card poly-card"><a class="poly-component__title" href="https://www.mercadolibre.com.mx/peluche/p/MLM1">Peluche Pikachu Pokémon</a></div>"""
    obs = parse_store_page(html, "mercadolibre")
    assert len(obs) == 1
    o = obs[0]
    assert o.external_id == "MLM3018016477" and o.price == 1599 and o.seller_type == "official_store"
    assert o.availability == "unknown"          # no se puede confirmar existencia en Mercado Libre
    radar.engine.process("mercadolibre", MonitorResult(observations=obs))
    assert radar.conn.execute("SELECT seller_grade FROM listings").fetchone()[0] == "A"


def test_soriana_tiles(radar):
    from bs4 import BeautifulSoup
    from pokeradar.monitors.retailers import SorianaMonitor
    html = """<div class="product-tile" data-pid="11924212"><a href="/cartas-pokemon-tcg-mini-tin-en-espanol/11924212.html">
      <img alt="Cartas Pokemon TCG Booster Bundle Ascended Heroes" data-src="https://www.soriana.com/x.jpg"/></a>
      <span class="price-pdp" value="899.00">$899.00</span><button class="btn-add-to-cart" disabled>Agotado</button></div>
      <div class="product-tile" data-pid="11929360"><a href="/lonchera-pokemon/11929360.html"><img alt="Lonchera Pokémon"/></a>
      <span class="price-pdp" value="265.30">$265.30</span><button class="btn-add-to-cart">Agregar</button></div>"""
    mon = SorianaMonitor("soriana", {"name": "Soriana"}, radar.client, radar.ctx)
    obs = [o for o in (mon.parse_tile(t, "https://www.soriana.com") for t in BeautifulSoup(html, "html.parser").select(".product-tile")) if o]
    assert len(obs) == 1 and obs[0].price == 899.0 and obs[0].availability == OUT_OF_STOCK
    assert obs[0].url == "https://www.soriana.com/cartas-pokemon-tcg-mini-tin-en-espanol/11924212.html"


def test_liverpool_and_walmart_alert_everything_and_go_first(radar):
    """En Liverpool y Walmart avisa de CUALQUIER producto TCG (aunque sea chico) y aparecen hasta arriba."""
    from pokeradar import present
    small = lambda code, ext, url: Observation(code, ext, url, "Pokémon TCG Blister 3 sobres Ascended Heroes", AVAILABLE, 249.0,
                                               seller_type="first_party")
    for code, url in (("liverpool", "https://www.liverpool.com.mx/x"), ("juguetibici", "https://juguetibici.com/x")):
        radar.engine.process(code, MonitorResult(), bootstrap=True)
        radar.engine.process(code, MonitorResult(observations=[small(code, "s1", url)]), bootstrap=False)
    kinds = [(r[0], r[1]) for r in radar.conn.execute("SELECT s.code, a.alert_type FROM alerts a JOIN stores s ON s.id=a.store_id")]
    assert kinds == [("liverpool", "NEW_LISTING")]          # en Juguetibici el blister no avisa
    html = present.render_site(radar.conn, radar.s)
    body = html[html.index("<main>"):]
    assert body.index("Liverpool") < body.index("Walmart") < body.index("Juguetibici")
    assert 'data-v="new"' in html and 'data-new="1"' in html          # Novedades se puede filtrar


def test_news_filter_excludes_videogames():
    from pokeradar.monitors.pokemon_news import is_tcg
    assert not is_tcg("Logo del Pase de Expansión de Pokémon Pokopia, Parte 2")
    assert not is_tcg("Tráiler de Fusion Dual de Pokémon Trading Card Game Pocket")
    assert is_tcg("Los Pokémon Megaevolución Z debutan en la expansión Mega Evolution—Flowing Fists de JCC Pokémon")


def test_special_alert_levels(radar, monkeypatch):
    """ETB, colecciones especiales y restocks: alerta especial (banner, foto, fijada). Chicos: sin sonido."""
    from pokeradar import alerts as al
    calls = []
    monkeypatch.setattr(al, "_tg", lambda s, method, payload: calls.append((method, payload)) or {"message_id": 7})
    radar.s.telegram_token, radar.s.telegram_chat_id = "1234567:" + "a" * 35, "99"
    STATE["shopify"] = [shopify_product(1, "Pokémon TCG Black Bolt Elite Trainer Box", False, "1199.00")]
    run(radar, "juguetibici")
    STATE["shopify"][0]["variants"][0]["available"] = True                    # restock de ETB
    STATE["shopify"].append(shopify_product(2, "Pokémon TCG Destined Rivals Booster Bundle", True, "899.00"))
    run(radar, "juguetibici")
    al.dispatch_pending(radar.conn, radar.s, log=lambda *a: None)
    methods = [m for m, _ in calls]
    assert methods.count("sendPhoto") == 1 and methods.count("pinChatMessage") == 1
    photo = next(p for m, p in calls if m == "sendPhoto")
    assert "RESTOCK" in photo["caption"] and photo["reply_markup"]["inline_keyboard"][0][0]["text"] == "🛒 COMPRAR AHORA"
    normal = [p for m, p in calls if m == "sendMessage"]
    assert len(normal) == 1 and "Booster Bundle" in normal[0]["text"] and normal[0]["disable_notification"] is False


def test_reseller_alerts_only_good_discounts(radar):
    """Revendedores = referencia. Telegram solo si hay buen descuento (10%+ abajo del retail o bajó 15%+ su precio)."""
    from pokeradar import present
    obs = lambda ext, title, price: Observation("colecciona", ext, f"https://colecciona.mx/products/{ext}", title,
                                                AVAILABLE, price, seller_type="reseller")
    radar.engine.process("liverpool", MonitorResult(observations=[Observation(
        "liverpool", "L1", "https://www.liverpool.com.mx/1", "Pokémon TCG Delta Reign Elite Trainer Box", AVAILABLE, 999.0,
        seller_type="first_party")]), bootstrap=True)
    radar.engine.process("colecciona", MonitorResult(observations=[
        obs("a", "Pokémon TCG Delta Reign Elite Trainer Box Español", 990.0),      # = retail -> solo referencia
        obs("b", "Pokémon TCG Black Bolt Booster Bundle", 1299.0),                 # caro -> nada
        obs("c", "(APARTADO) Pokémon TCG Flowing Fists ETB", 90.0),                # apartado -> ignorado
        obs("d", "Pokémon TCG - Gemstone - Booster Box - Vol.5 - Chino", 1590.0),  # edición china -> ignorado
        obs("f", "Pokémon TCG Flowing Fists - Booster Box (ESPAÑOL)(PREVENTA)", 390.0),  # anticipo -> ignorado
        obs("e", "Pokémon TCG Destined Rivals Booster Bundle", 480.0),             # 14% abajo de 560 -> AVISA
    ]))
    assert [r[0] for r in radar.conn.execute("SELECT alert_type FROM alerts")] == ["DEAL"]
    assert "DESCUENTO EN REVENDEDOR" in radar.conn.execute("SELECT message FROM alerts").fetchone()[0]
    assert {d["external_id"] for d in present.current_deals(radar.conn, radar.s)} == {"a", "e"}   # página: referencia
    # el revendedor sube la ETB a 1,300 y luego la baja a 1,050 (-19% de su precio) -> avisa
    radar.engine.process("colecciona", MonitorResult(observations=[obs("a", "Pokémon TCG Delta Reign Elite Trainer Box Español", 1300.0)]))
    radar.engine.process("colecciona", MonitorResult(observations=[obs("a", "Pokémon TCG Delta Reign Elite Trainer Box Español", 1050.0)]))
    msgs = [r[0] for r in radar.conn.execute("SELECT message FROM alerts ORDER BY id")]
    assert len(msgs) == 2 and "bajó 19%" in msgs[1]
    html = present.render_site(radar.conn, radar.s)
    assert "colecciona.mx/products" not in html[html.index("<main>"):html.index("Revendedores (solo referencia)")]


def test_disappeared_items_stop_showing_as_available(radar):
    """Si un producto deja de aparecer en la búsqueda de una tienda, deja de mostrarse como disponible."""
    from pokeradar import present
    o = lambda ext, t: Observation("soriana", ext, f"https://www.soriana.com/{ext}.html", t, AVAILABLE, 999.0, seller_type="first_party")
    radar.engine.process("soriana", MonitorResult(observations=[o("1", "Pokémon TCG Pitch Black Elite Trainer Box"),
                                                                o("2", "Pokémon TCG Delta Reign Elite Trainer Box")]))
    for _ in range(3):   # búsqueda parcial: 3 vueltas sin verlo
        radar.engine.process("soriana", MonitorResult(observations=[o("1", "Pokémon TCG Pitch Black Elite Trainer Box")]))
    av = dict(radar.conn.execute("SELECT external_id, availability FROM listings").fetchall())
    assert av == {"1": "available", "2": "removed"}


def test_liverpool_pdp_stock():
    from pokeradar.monitors.retailers import LiverpoolMonitor
    assert LiverpoolMonitor.pdp_availability('x "inventoryStatus":true y') == AVAILABLE
    assert LiverpoolMonitor.pdp_availability('x \\"inventoryStatus\\":false y') == OUT_OF_STOCK


def test_gameplanet_availability_parsing():
    """Gameplanet: JSON-LD si existe; si no, availableForSale; si no, el texto del botón."""
    from pokeradar.models import PREORDER, UNKNOWN
    from pokeradar.monitors.stores import GameplanetMonitor
    mon = GameplanetMonitor("gameplanet", {"name": "Gameplanet"}, None, None)
    head = ('<meta property="og:title" content="POKEMON TRADING CARD GAME MEGA EVOLUTION ME02 PHANTASMAL FLAMES ELITE">'
            '<meta property="product:price:amount" content="1299.00">')
    url = "https://gameplanet.com/products/pokemon-trading-card-game-me02-phantasmal-flames-elite-0196214124813"
    ld = ('<script type="application/ld+json">{"@type":"Product","name":"POKEMON TCG ELITE TRAINER BOX","sku":"1",'
          '"offers":{"@type":"Offer","price":"999","availability":"https://schema.org/OutOfStock"}}</script>')
    obs, how = mon.parse_gameplanet(ld, url)
    assert (obs.availability, how, obs.seller_type) == (OUT_OF_STOCK, "jsonld", "first_party")
    obs, how = mon.parse_gameplanet(head + r'self.__next_f.push("\"availableForSale\":true")', url)
    assert (obs.availability, how, obs.price) == (AVAILABLE, "availableForSale", 1299.0)
    obs, how = mon.parse_gameplanet(head + '<button class="x"><span>Agregar al carrito</span></button>', url)
    assert (obs.availability, how) == (AVAILABLE, "boton")
    assert mon.parse_gameplanet(head + "<button>Preventa</button>", url)[0].availability == PREORDER
    assert mon.parse_gameplanet(head + "<button>Agotado</button>", url)[0].availability == OUT_OF_STOCK
    assert mon.parse_gameplanet(head, url)[0].availability == UNKNOWN
    ld_none = ld.replace(',"availability":"https://schema.org/OutOfStock"', "")
    assert mon.parse_gameplanet(ld_none, url)[0].availability == OUT_OF_STOCK    # sin campo = agotado
    assert classify.category_of(obs.title)[0] == "elite_trainer_box"


def test_gameplanet_registered(radar):
    from pokeradar.monitors import REGISTRY
    assert radar.s.stores["gameplanet"]["method"] in REGISTRY
    assert "gameplanet.com" in radar.s.allowed_domains
    from pokeradar import present
    html = present.alert_html("RESTOCK", title="X", store="Gameplanet", price=999, category="elite_trainer_box",
                              priority="P2", seller=None, direct=True, note=radar.s.stores["gameplanet"]["alert_note"])
    assert "Recoger en sucursal" in html


# ----------------------------------------------------------------------------- carril rápido
def test_wanted_matching_es_en():
    from pokeradar.fastlane import load_wanted, match_wanted
    W = load_wanted()
    ok = {
        "POKEMON TCG 30TH CELEBRATION ELITE TRAINER BOX INGLES": "etb-30th",
        "Pokémon JCC Evoluciones Prismáticas Caja de Entrenador Élite": "etb-prismatic",
        "pokemon-tcg-scarlet-and-violet-8-5-prismatic-evolutions-elite-trainer-box-ingles-0196214105400": "etb-prismatic",
        "Pokémon TCG Escarlata y Púrpura 151 Lote de Sobres": "bb-151",
        "Team Rocket Moltres ex Ultra-Premium Collection": "upc-moltres",
        "Pokémon TCG Rivales Predestinados Caja de Entrenador Élite": "etb-destined-rivals",
    }
    for title, wid in ok.items():
        assert (match_wanted(W, title) or type("x", (), {"id": None})).id == wid, title
    for title in ["prismatic-evolutions-mini-tins-espanol", "POKEMON TCG 151 ELITE TRAINER BOX",
                  "pokemon-tcg-black-bolt-elite-trainer-box", "Pokemon 30th celebration mini tin",
                  "Charizard ex Super Premium Collection"]:
        assert match_wanted(W, title) is None, title


def test_fastlane_alerts_only_after_double_confirmation(tmp_path, monkeypatch):
    from pokeradar import fastlane
    from pokeradar.models import Observation
    from pokeradar.settings import load_settings
    s = load_settings(db_path=tmp_path / "x.db")
    monkeypatch.setattr(fastlane, "discover", lambda *a, **k: {})
    fl = fastlane.FastLane(s, log=lambda *_: None, state_path=tmp_path / "fl.json")
    fl.confirm_after = 0
    url = fl.wanted[0].urls[0]
    seq = []
    monkeypatch.setattr(fastlane, "check_page", lambda code, u, *a, **k: Observation(
        store_code=code, external_id=u, url=u, title="T", availability=seq.pop(0), price=1999.0))
    fired = []
    monkeypatch.setattr(fl, "fire", lambda w, obs, *a, **k: fired.append((w.id, obs.availability)))
    urls = {url: {"wanted": fl.wanted[0].id, "store": "walmart"}}
    seq[:] = ["out_of_stock"]
    fl.check_store("walmart", urls)                     # primera vez agotado: nada
    seq[:] = ["available", "out_of_stock"]
    fl.check_store("walmart", urls)                     # parpadeo: no se confirma, no avisa
    assert fired == []
    seq[:] = ["available", "available"]
    fl.check_store("walmart", urls)                     # confirmado 2 veces: avisa
    assert fired == [(fl.wanted[0].id, "available")]
    seq[:] = ["available"]
    fl.check_store("walmart", urls)                     # sigue disponible: no repite
    assert len(fired) == 1


def test_comprador_only_official_stores():
    from pokeradar.comprador import NEVER_CLICK, store_for
    assert store_for("https://www.liverpool.com.mx/tienda/pdp/x/123")["name"] == "Liverpool"
    assert store_for("https://gameplanet.com/products/x")["name"] == "Gameplanet"
    assert store_for("https://evil.example.com/?u=walmart.com.mx") is None
    assert store_for("http://www.walmart.com.mx/ip/x") is None
    assert NEVER_CLICK.search("Pagar ahora") and NEVER_CLICK.search("Realizar pedido")


def test_fastlane_walmart_category_first_party_only(tmp_path, monkeypatch):
    from pokeradar import fastlane
    from pokeradar.settings import load_settings
    s = load_settings(db_path=tmp_path / "x.db")
    fl = fastlane.FastLane(s, log=lambda *_: None, state_path=tmp_path / "fl.json")
    items = [
        {"usItemId": "00019621412992", "name": "Cartas Pokémon TCG Team Rockets Moltres ex Ultra Premium en Inglés",
         "canonicalUrl": "/ip/x/00019621412992", "sellerName": "Tienda Patito", "availabilityStatus": "IN_STOCK"},
        {"usItemId": "00019621415884", "name": "Cartas Coleccionables Pokemon TCG 30th Celebration Booster Bundle 6 Pack",
         "canonicalUrl": "/ip/y/00019621415884", "sellerName": "Walmart", "availabilityStatus": "IN_STOCK",
         "priceInfo": {"currentPrice": {"price": 899}}},
        {"usItemId": "1", "name": "Peluche Pikachu", "canonicalUrl": "/ip/z/1", "sellerName": "Walmart"},
    ]
    found = fl.walmart_find(items)
    assert found["00019621412992"][1].availability == "out_of_stock"      # Marketplace: no cuenta
    assert found["00019621415884"][0].id == "bb-30th"
    assert found["00019621415884"][1].availability == "available" and found["00019621415884"][1].price == 899
    assert "1" not in found


def test_shopify_force_mxn_sends_currency_cookie():
    from pokeradar.monitors.stores import ShopifyMonitor
    seen = {}

    class Resp:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"products": []}

    class Client:
        def get(self, url, params=None, headers=None, **k):
            seen["h"] = headers
            return Resp()

    class Ctx:
        def log(self, *a): pass
    mon = ShopifyMonitor("mexplay", {"name": "Mexplay", "base_url": "https://www.mexplay.com",
                                     "collection_handles": ["pkm-etb"], "force_mxn": True, "reseller": True}, Client(), Ctx())
    mon.run()
    assert "cart_currency=MXN" in seen["h"]["Cookie"]


def test_wanted_items_in_resellers_always_show_as_reference(radar):
    """LOS QUIERO en revendedores se ven en la página aunque estén caros, y el filtro no los esconde."""
    from pokeradar import present
    o = lambda store, ext, title, price, av=AVAILABLE: Observation(store, ext, f"https://{store}.test/products/{ext}", title,
                                                                    av, price, seller_type="reseller")
    radar.engine.process("colecciona", MonitorResult(observations=[
        o("colecciona", "wf", "Pokémon TCG Unova White Flare Elite Trainer Box", 2499.0)]))
    radar.engine.process("kantocards", MonitorResult(observations=[
        o("kantocards", "wf", "Elite Trainer Box White Flare", 2199.0, OUT_OF_STOCK)]))
    radar.engine.process("mexplay", MonitorResult(observations=[
        o("mexplay", "wf", "Pokémon TCG White Flare Elite Trainer Box", 2350.0)]))
    groups = dict(present.wanted_reseller_listings(radar.conn, radar.s))
    wf = groups["White Flare — Elite Trainer Box"]
    assert [d["store_code"] if "store_code" in d else d["store_name"] for d in wf] == ["Mexplay", "Colecciona", "Kanto Cards"]
    html = present.render_site(radar.conn, radar.s)
    sec = html[html.index("LOS QUIERO en revendedores"):]
    assert "2,499" in sec and "2,199" in sec and "Agotado" in sec and 'class="item ref"' in sec


def test_gameplanet_overpriced_is_reference_only_and_resellers_show_as_stores(radar):
    """Gameplanet a precio de revendedor (ETB a $2,999) no sale como venta directa ni alerta; revendedores salen como tiendas."""
    from pokeradar import present
    from pokeradar.monitors.stores import GameplanetMonitor
    mon = GameplanetMonitor("gameplanet", radar.s.stores["gameplanet"], None, None)
    mk = lambda ext, t, p: Observation("gameplanet", ext, f"https://gameplanet.com/products/{ext}", t, AVAILABLE, p,
                                       seller_type="first_party")
    caro, normal = mk("a", "POKEMON TCG MEGA EVOLUTION ASCENDED HEROES ELITE TRAINER BOX INGLES", 2999.99), \
        mk("b", "POKEMON TCG MEGA EVOLUTION PERFECT ORDER ELITE TRAINER BOX INGLES", 1399.99)
    mon._flag_overpriced(caro); mon._flag_overpriced(normal)
    assert caro.seller_type == "reseller" and normal.seller_type == "first_party"
    radar.engine.process("gameplanet", MonitorResult(observations=[caro, normal]))
    assert radar.conn.execute("SELECT COUNT(*) FROM alerts WHERE alert_type!='DEAL'").fetchone()[0] <= 1
    radar.engine.process("mexplay", MonitorResult(observations=[Observation(
        "mexplay", "m1", "https://www.mexplay.com/products/m1", "Pokémon TCG Perfect Order Elite Trainer Box", AVAILABLE, 1000.0,
        seller_type="reseller")]))
    radar.s.stores["mexplay"]["enabled"] = True
    html = present.render_site(radar.conn, radar.s)
    main = html[html.index("<main>"):html.index("Revendedores — solo referencia")]
    assert "ASCENDED HEROES ELITE" not in main and "PERFECT ORDER ELITE TRAINER BOX INGLES" in main
    assert 'data-s="mexplay"' in html and 'class="store refbox" data-store="mexplay"' in html
    assert "mixup" not in radar.s.stores


def test_fastlane_vtex_uses_catalog_stock_not_page(monkeypatch):
    """Chedraui/Juguetron: el carril rápido usa el inventario del catálogo VTEX (la página puede decir InStock agotado)."""
    from pokeradar import fastlane
    from pokeradar.settings import load_settings
    s = load_settings()
    prod = lambda qty, seller="1": [{"productId": "9", "productName": "Pokémon TCG Elite Trainer Box White Flare",
        "brand": "Pokémon", "link": "https://www.chedraui.com.mx/etb-white-flare/p",
        "items": [{"itemId": "1", "sellers": [{"sellerId": seller, "sellerDefault": True,
                   "commertialOffer": {"AvailableQuantity": qty, "IsAvailable": qty > 0, "Price": 1199.0}}]}]}]
    state = {"body": prod(0)}

    def handler(req):
        if req.url.path.endswith("robots.txt"):
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        assert "/api/catalog_system/pub/products/search/etb-white-flare/p" in str(req.url)
        return httpx.Response(200, json=state["body"])
    c = SafeClient("UA", ["chedraui.com.mx"], min_interval=0, transport=httpx.MockTransport(handler))
    url = "https://www.chedraui.com.mx/etb-white-flare/p"
    assert fastlane.check_page("chedraui", url, c, s).availability == OUT_OF_STOCK
    state["body"] = prod(5)
    o = fastlane.check_page("chedraui", url, c, s)
    assert o.availability == AVAILABLE and o.price == 1199.0 and o.url == url
    state["body"] = prod(5, seller="otro")
    assert fastlane.check_page("chedraui", url, c, s).availability == OUT_OF_STOCK
    state["body"] = []
    assert fastlane.check_page("chedraui", url, c, s).availability == OUT_OF_STOCK


def test_price_flapping_and_out_of_stock_do_not_repeat_price_drop(radar):
    """Chedraui sube y baja el precio de un producto agotado ($370 ↔ $296): no debe avisar; y disponible, solo 1 vez."""
    mk = lambda price, av: MonitorResult(observations=[Observation(
        "juguetron", "ts", "https://www.juguetron.mx/ts/p", "Pokémon TCG Elite Trainer Box Tech", av, price,
        seller_type="first_party")])
    count = lambda: radar.conn.execute("SELECT COUNT(*) FROM alerts WHERE alert_type='PRICE_DROP'").fetchone()[0]
    radar.engine.process("juguetron", mk(370.0, OUT_OF_STOCK), bootstrap=True)
    for _ in range(3):
        radar.engine.process("juguetron", mk(296.0, OUT_OF_STOCK))
        radar.engine.process("juguetron", mk(370.0, OUT_OF_STOCK))
    assert count() == 0                                   # agotado: nunca avisa baja de precio
    for _ in range(2):
        radar.engine.process("juguetron", mk(370.0, AVAILABLE))
        radar.engine.process("juguetron", mk(370.0, AVAILABLE))
    radar.conn.execute("UPDATE alerts SET timestamp='2020-01-01T00:00:00+00:00'")   # que expire el dedupe corto
    for _ in range(3):
        radar.engine.process("juguetron", mk(296.0, AVAILABLE))
        radar.engine.process("juguetron", mk(370.0, AVAILABLE))
        radar.conn.execute("UPDATE alerts SET timestamp=datetime('now','-2 hours') WHERE alert_type='PRICE_DROP'")
    assert count() == 1                                   # disponible: un solo aviso a $296 en la semana
