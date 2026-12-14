"""🎯 Carril rápido: vigila SOLO los productos de config/wanted.yaml ("LOS QUIERO") cada 30–60 segundos.

Pensado para correr 24/7 en un servidor (Oracle Cloud). Hace tres cosas:

1. Descubre (cada ~20 min) en qué páginas de Walmart, Liverpool, Gameplanet y Juguetron están esos productos,
   reconociéndolos por nombre en inglés o español. También usa los links exactos de wanted.yaml.
2. Revisa cada página cada 30–60 s (según la tienda). Si un producto pasa a disponible o preventa, lo vuelve
   a confirmar a los pocos segundos (evita falsos "hay stock" de un instante) y entonces:
   - manda alerta 🚨 a Telegram con botón directo,
   - manda push URGENTE al iPhone por ntfy (suena aunque el iPhone esté en silencio si así lo configuras),
   - avisa a la COMPRA ASISTIDA de tu computadora (pokeradar/comprador.py), que abre el producto en tu Chrome.
3. Si una tienda bloquea (antibot), NO lo evade: espera cada vez más y te avisa una sola vez.

Se usa el mismo cliente respetuoso del radar (dominios oficiales, robots.txt, mínimo 2 s entre peticiones
al mismo sitio)."""
from __future__ import annotations

import json
import random
import re
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import yaml

from . import alerts
from .classify import is_pokemon_tcg, norm
from .http import RobotsDisallowed, SafeClient, SourceBlocked
from .models import AVAILABLE, BUYABLE, OUT_OF_STOCK, PREORDER, UNKNOWN, Observation
from .present import esc, money
from .settings import ROOT

MX = ZoneInfo("America/Mexico_City")
WANTED_PATH = ROOT / "config" / "wanted.yaml"
STATE_PATH = ROOT / "data" / "fastlane.json"
STATUS_ES = {AVAILABLE: "Disponible", PREORDER: "Preventa", OUT_OF_STOCK: "Agotado", UNKNOWN: "Sin dato"}

DEFAULT_STORES = {          # segundos entre revisiones de cada producto vigilado en esa tienda
    "liverpool": 15,
    "gameplanet": 15,
    "walmart": 45,           # Walmart tiene antibot: más espaciado
    "juguetron": 30,
    "chedraui": 90,
}


# =========================================================================== lista "LOS QUIERO"
@dataclass
class Wanted:
    id: str
    name: str
    all: list[list[str]]
    exclude: list[str] = field(default_factory=list)
    urls: list[str] = field(default_factory=list)

    def matches(self, text: str) -> bool:
        t = " " + norm(text.replace("-", " ").replace("_", " ")) + " "
        if any(f" {norm(x)} " in t or (len(norm(x)) > 4 and norm(x) in t) for x in self.exclude):
            return False
        return all(any(f" {norm(x)} " in t or (len(norm(x)) > 4 and norm(x) in t) for x in group)
                   for group in self.all)


def load_wanted(path: Path = WANTED_PATH) -> list[Wanted]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [Wanted(id=w["id"], name=w["name"], all=w["all"], exclude=w.get("exclude") or [],
                   urls=[u.split("?")[0] for u in (w.get("urls") or [])]) for w in data.get("wanted", [])]


def match_wanted(wanted: list[Wanted], text: str) -> Wanted | None:
    for w in wanted:
        if w.matches(text):
            return w
    return None


# =========================================================================== revisión de UNA página
def store_of(url: str, settings) -> str | None:
    from urllib.parse import urlparse
    host = urlparse(url).hostname or ""
    for code, cfg in settings.stores.items():
        d = cfg.get("official_domain", "")
        if d and (host == d or host.endswith("." + d)):
            return code
    return None


class _Ctx:
    """Contexto mínimo para reutilizar los monitores del radar en modo 'solo descubrir'."""

    def __init__(self, log):
        self.log, self._kv = log, {}

    def watch_urls(self, code):
        return []

    def unwatch(self, url):
        pass

    def keywords(self):
        return []

    def kv_get(self, k, d=None):
        return self._kv.get(k, d)

    def kv_set(self, k, v):
        self._kv[k] = v


def _title_from_html(html: str) -> str:
    from .monitors.base import extract_jsonld_products, meta_content
    p = extract_jsonld_products(html)
    if p and p[0].get("name"):
        return str(p[0]["name"])
    t = meta_content(html, "og:title")
    if t:
        return t.split(" | ")[0]
    m = re.search(r"<title>(.*?)</title>", html, re.S | re.I)
    return re.sub(r"\s+", " ", m.group(1)).split(" | ")[0].strip() if m else ""


def check_page(code: str, url: str, client: SafeClient, settings, log=print) -> Observation | None:
    """Lee UNA página de producto y devuelve su estado (o None si no se pudo leer)."""
    url = url.split("#")[0]
    if (settings.stores.get(code) or {}).get("method") == "shopify":
        base = url.split("?")[0].rstrip("/")
        try:
            r = client.get(base + ".js")                 # endpoint público de Shopify: {"available": true/false}
            if r.status_code == 200 and r.text.lstrip().startswith("{"):
                p = r.json()
                price = (p.get("price") or 0) / 100 or None
                return Observation(store_code=code, external_id=str(p.get("id") or base), url=base,
                                   title=p.get("title") or "", availability=AVAILABLE if p.get("available") else OUT_OF_STOCK,
                                   price=price, seller=settings.stores[code].get("name"),
                                   seller_type="reseller" if settings.stores[code].get("reseller") else "first_party")
        except RobotsDisallowed:
            pass
    if (settings.stores.get(code) or {}).get("method") == "vtex":
        # Chedraui / Juguetron (VTEX): la página puede decir "InStock" aunque esté agotado; el catálogo
        # oficial da el inventario real del vendedor (el mismo dato que usa la revisión normal).
        return _check_vtex(code, url, client, settings, log)
    r = client.get(url)
    if r.status_code in (404, 410):
        return Observation(store_code=code, external_id=url, url=url, title="", availability=OUT_OF_STOCK)
    if r.status_code != 200:
        return None
    html = r.text
    if code == "walmart":
        from .monitors.walmart import items_from_next_data, obs_from_item, WalmartMonitor
        pid = re.search(r"/(\d{8,})", url)
        items = items_from_next_data(html)
        main = next((it for it in items if pid and str(it.get("usItemId") or it.get("id") or "") == pid.group(1)), None)
        main = main or (items[0] if items else None)
        if main:
            obs, why = obs_from_item(code, main)
            if obs:
                obs.url = url
                return obs
            if why == "marketplace":   # lo vende un tercero: para ti cuenta como NO disponible
                return Observation(store_code=code, external_id=url, url=url, availability=OUT_OF_STOCK,
                                   title=main.get("name") or "", seller="Marketplace", seller_type="marketplace_seller")
        mon = WalmartMonitor(code, settings.stores.get(code, {}), client, _Ctx(log))
        return mon._from_jsonld(html, url)
    if code == "liverpool":
        from .monitors.retailers import LiverpoolMonitor
        from .monitors.base import meta_content, parse_price
        price = parse_price(meta_content(html, "product:price:amount"))
        return Observation(store_code=code, external_id=url, url=url, title=_title_from_html(html),
                           availability=LiverpoolMonitor.pdp_availability(html), price=price,
                           seller="Liverpool", seller_type="first_party")
    if code == "gameplanet":
        from .monitors.stores import GameplanetMonitor
        mon = GameplanetMonitor(code, settings.stores.get(code, {"name": "Gameplanet"}), client, _Ctx(log))
        obs, _ = mon.parse_gameplanet(html, url)
        return obs
    # Genérico (Juguetron y otras): datos estructurados de la página.
    from .monitors.base import extract_jsonld_products, parse_price, schema_availability, text_availability
    prods = extract_jsonld_products(html)
    if prods:
        p = prods[0]
        offers = p.get("offers") or {}
        if isinstance(offers, list):
            offers = offers[0] if offers else {}
        if offers.get("offers"):                      # AggregateOffer
            offers = offers["offers"][0] if isinstance(offers["offers"], list) else offers["offers"]
        av = schema_availability(offers.get("availability"))
        return Observation(store_code=code, external_id=url, url=url, title=str(p.get("name") or ""),
                           availability=av if av != UNKNOWN else text_availability(html),
                           price=parse_price(offers.get("price") or offers.get("lowPrice")),
                           seller=settings.stores.get(code, {}).get("name"), seller_type="first_party")
    return Observation(store_code=code, external_id=url, url=url, title=_title_from_html(html),
                       availability=text_availability(html))


def _check_vtex(code: str, url: str, client: SafeClient, settings, log=print) -> Observation | None:
    from urllib.parse import urlparse
    from .monitors.retailers import VtexMonitor
    cfg = settings.stores[code]
    base = cfg.get("base_url", "").rstrip("/") or f"https://{urlparse(url).hostname}"
    m = re.search(r"/([^/?#]+)/p/?(?:[?#]|$)", url)
    if not m:
        return None
    r = client.get(f"{base}/api/catalog_system/pub/products/search/{m.group(1)}/p")
    if r.status_code != 200:
        return None
    prods = r.json() or []
    if not prods:                                  # ya no existe en el catálogo
        return Observation(store_code=code, external_id=url, url=url, title="", availability=OUT_OF_STOCK)
    obs = VtexMonitor(code, cfg, client, _Ctx(log)).parse_product(prods[0], base, set())
    if not obs:
        return None
    best = next((o for o in obs if o.seller_type == "first_party" and o.availability == AVAILABLE), None)
    o = best or next((o for o in obs if o.seller_type == "first_party"), obs[0])
    if o.seller_type != "first_party":             # lo vende un tercero: para ti cuenta como NO disponible
        o.availability = OUT_OF_STOCK
    o.url = url
    return o


# =========================================================================== descubrimiento
def discover(settings, client: SafeClient, wanted: list[Wanted], stores: list[str], log=print) -> dict[str, tuple[str, str]]:
    """Devuelve {url: (wanted_id, store)} encontrados en las búsquedas/catálogos oficiales de cada tienda."""
    from .monitors import REGISTRY
    found: dict[str, tuple[str, str]] = {}
    for code in stores:
        cfg = dict(settings.stores.get(code) or {})
        if not cfg.get("enabled"):
            continue
        try:
            if code == "gameplanet":
                from .monitors.stores import GameplanetMonitor
                mon = GameplanetMonitor(code, cfg, client, _Ctx(log))
                for u in mon.discover():
                    slug = u.rstrip("/").rsplit("/", 1)[-1]
                    w = match_wanted(wanted, slug)
                    if w:
                        found[u] = (w.id, code)
                continue
            cfg["max_pdp_checks"] = 0                # solo buscar; las existencias las revisa el carril rápido
            mon = REGISTRY[cfg["method"]](code, cfg, client, _Ctx(log))
            res = mon.run()
            for o in res.observations:
                if o.seller_type not in ("first_party", "official_store", "reseller"):
                    continue
                w = match_wanted(wanted, o.title)
                if w and is_pokemon_tcg(o.title):
                    found[o.url.split("?")[0]] = (w.id, code)
        except SourceBlocked as exc:
            log(f"[carril] {code}: bloqueado al buscar ({exc}); se usan los links que ya tenía")
        except Exception as exc:
            log(f"[carril] {code}: no pude buscar ({type(exc).__name__}: {exc})")
    return found


# =========================================================================== avisos
def ntfy(settings_topic: str | None, title: str, body: str, url: str | None, *, urgent: bool = True,
         machine: dict | None = None, log=print) -> None:
    """Push al iPhone (app ntfy) y, en un tema aparte, la orden para la compra asistida."""
    if not settings_topic:
        return
    try:
        msg = {"topic": settings_topic, "title": title, "message": body, "priority": 5 if urgent else 3,
               "tags": ["rotating_light"]}
        if url:
            msg["click"] = url
            msg["actions"] = [{"action": "view", "label": "COMPRAR", "url": url}]
        httpx.post("https://ntfy.sh/", json=msg, timeout=15)
        if machine:
            httpx.post("https://ntfy.sh/", json={"topic": settings_topic + "-compra", "message": json.dumps(machine)},
                       timeout=15)
    except Exception as exc:
        log(f"[carril] ntfy falló: {exc}")


def drop_html(w: Wanted, obs: Observation, store_name: str, *, first_seen: bool, note: str | None) -> str:
    estado = "PREVENTA ABIERTA" if obs.availability == PREORDER else "HAY STOCK"
    lines = [f"🎯🚨 <b>LOS QUIERO — {estado}</b> 🚨🎯", "", f"<b>{esc(w.name)}</b>",
             f"🏬 <b>{esc(store_name)}</b>"]
    if obs.title:
        lines.append(f"📦 {esc(obs.title)}")
    if obs.price:
        lines.append(f"💰 <b>{money(obs.price)} MXN</b>")
    if first_seen:
        lines.append("ℹ️ Ya estaba disponible cuando empecé a vigilarlo.")
    if note:
        lines.append(f"📍 {esc(note)}")
    lines.append("✅ Confirmado 2 veces · 🖥️ Compra asistida avisada")
    lines.append(f"🕑 {datetime.now(MX).strftime('%H:%M:%S')}")
    return "\n".join(lines)


# =========================================================================== el carril
class FastLane:
    def __init__(self, settings, log=print, client: SafeClient | None = None, state_path: Path = STATE_PATH):
        self.s, self.log = settings, log
        fl = settings.raw.get("fastlane") or {}
        self.intervals = {**DEFAULT_STORES, **(fl.get("stores") or {})}
        self.discovery_every = float(fl.get("discovery_minutes", 5)) * 60
        self.confirm_after = float(fl.get("confirm_seconds", 4))
        self.realert_minutes = float(fl.get("realert_minutes", 30))
        import os
        self.topic = (os.getenv("NTFY_TOPIC") or "").strip() or None
        self.client = client or SafeClient(settings.user_agent, settings.allowed_domains)
        self.state_path = state_path
        self.state = self._load()
        self.wanted = load_wanted()
        self.next_due: dict[str, float] = {}
        self.backoff: dict[str, float] = {}
        self.fails: dict[str, int] = {}

    # ---------------- estado
    def _load(self) -> dict:
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except Exception:
            return {"urls": {}, "last_discovery": 0}

    def _save(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.state_path)

    def _tg(self, text: str, url: str | None = None, level: str = "normal") -> None:
        if not (self.s.telegram_token and self.s.telegram_chat_id):
            self.log(re.sub(r"<[^>]+>", "", text))
            return
        try:
            if level == "drop":
                payload = {"chat_id": self.s.telegram_chat_id, "text": text, "parse_mode": "HTML",
                           "link_preview_options": {"is_disabled": True}}
                if url:
                    payload["reply_markup"] = {"inline_keyboard": [[{"text": "🛒 COMPRAR YA", "url": url}]]}
                msg = alerts._tg(self.s, "sendMessage", payload)
                try:
                    alerts._tg(self.s, "pinChatMessage", {"chat_id": self.s.telegram_chat_id,
                                                          "message_id": msg["message_id"], "disable_notification": True})
                except Exception:
                    pass
            else:
                alerts.send_telegram(self.s, text, url, level=level)
        except Exception as exc:
            self.log(f"[carril] Telegram falló: {exc}")

    # ---------------- lista de URLs vigiladas
    def urls(self) -> dict[str, dict]:
        out = {}
        ids = {w.id for w in self.wanted}
        for w in self.wanted:
            for u in w.urls:
                code = store_of(u, self.s)
                if code and code != "walmart" and not self.s.stores[code].get("reseller"):  # Walmart va por categoría; revendedores: solo referencia
                    out[u] = {"wanted": w.id, "store": code, "origin": "manual"}
        for u, info in self.state["urls"].items():
            if not u.startswith("http"):
                continue
            if info.get("origin") == "descubierto" and info.get("wanted") in ids and u not in out \
                    and info.get("store") != "walmart" and not self.s.stores.get(info.get("store"), {}).get("reseller"):
                out[u] = info
        return out

    def rediscover(self, force: bool = False) -> None:
        if not force and time.time() - self.state.get("last_discovery", 0) < self.discovery_every:
            return
        self.wanted = load_wanted()
        # Walmart va por categoría; los revendedores no entran al carril rápido (solo referencia de precio)
        stores = [c for c in self.intervals if c in self.s.stores and c != "walmart"
                  and not self.s.stores[c].get("reseller")]
        found = discover(self.s, self.client, self.wanted, stores, self.log)
        names = {w.id: w.name for w in self.wanted}
        new = []
        for u, (wid, code) in found.items():
            info = self.state["urls"].setdefault(u, {})
            if not info:
                new.append((wid, code, u))
            info.update({"wanted": wid, "store": code, "origin": info.get("origin", "descubierto")})
        self.state["last_discovery"] = time.time()
        self._save()
        if new and self.state.get("announced_start"):
            lines = ["🔎 <b>Carril rápido: encontré más tiendas para tus productos</b>", ""]
            for wid, code, u in new[:15]:
                lines.append(f"• {esc(names.get(wid, wid))} → {esc(self.s.stores[code]['name'].split(' —')[0])}")
            self._tg("\n".join(lines))
        self.log(f"[carril] descubrimiento: {len(found)} páginas ({len(new)} nuevas)")

    # ---------------- revisión
    def _check(self, code: str, url: str) -> Observation | None:
        try:
            return check_page(code, url, self.client, self.s, self.log)
        except RobotsDisallowed:
            self.log(f"[carril] robots.txt no permite {url}; se omite")
            return None

    def check_store(self, code: str, urls: dict[str, dict]) -> None:
        names = {w.id: w for w in self.wanted}
        for u, info in urls.items():
            w = names.get(info["wanted"])
            if not w:
                continue
            obs = self._check(code, u)
            if obs is not None:
                self.evaluate(code, u, info, w, obs, lambda: self._check(code, u))
        self._save()

    def evaluate(self, code: str, key: str, info: dict, w: Wanted, obs: Observation, recheck) -> None:
        """Compara con el estado anterior; si pasó a comprable, re-confirma y dispara la alerta."""
        store_name = self.s.stores.get(code, {}).get("name", code).split(" —")[0]
        note = self.s.stores.get(code, {}).get("alert_note")
        st = self.state["urls"].setdefault(key, {**info})
        prev = st.get("availability")
        first_seen = prev is None
        st.update({"availability": obs.availability, "price": obs.price, "title": obs.title or st.get("title"),
                   "last_check": time.time(), "wanted": w.id, "store": code,
                   "origin": info.get("origin", st.get("origin"))})
        # Solo venta directa a precio normal (ej. Gameplanet a precio de revendedor no cuenta)
        buyable_now = obs.availability in BUYABLE and obs.seller_type not in ("reseller", "marketplace_seller")
        was_buyable = prev in BUYABLE
        recently = time.time() - st.get("last_alert", 0) < self.realert_minutes * 60
        if buyable_now and (not was_buyable or first_seen) and not recently:
            time.sleep(self.confirm_after)                       # doble confirmación
            again = recheck()
            if not again or again.availability not in BUYABLE:
                self.log(f"[carril] {code} {w.id}: parpadeo de stock descartado")
                st["availability"] = again.availability if again else prev
                return
            st["last_alert"] = time.time()
            self.fire(w, again, store_name, first_seen=first_seen, note=note)
        elif prev != obs.availability:
            self.log(f"[carril] {code} {w.id}: {STATUS_ES.get(prev, prev)} → {STATUS_ES.get(obs.availability)}")

    # ---------------- Walmart: su página de producto bloquea servidores, la de categoría no
    def walmart_items(self, pages: list[str]) -> list[dict]:
        from .monitors.walmart import items_from_next_data
        out = []
        for u in pages:
            r = self.client.get(u)
            if r.status_code == 200:
                out += items_from_next_data(r.text)
        return out

    def walmart_find(self, items: list[dict]) -> dict[str, tuple[Wanted, Observation]]:
        """{usItemId: (wanted, observación)} para los productos LOS QUIERO que aparecen en la categoría.
        Si Walmart no lo vende directo (solo Marketplace), cuenta como agotado para ti."""
        from .monitors.walmart import obs_from_item
        ids = {}
        for w in self.wanted:
            for u in w.urls:
                m = re.search(r"walmart\.com\.mx/ip/[^/]+/(\d{8,})", u)
                if m:
                    ids[m.group(1)] = w
        found = {}
        for it in items:
            iid = str(it.get("usItemId") or it.get("id") or "")
            name = it.get("name") or it.get("productName") or ""
            w = ids.get(iid) or match_wanted(self.wanted, name)
            if not w or not is_pokemon_tcg(name):
                continue
            obs, why = obs_from_item("walmart", it)
            if obs is None:
                from .monitors.walmart import BASE
                from urllib.parse import urljoin
                obs = Observation(store_code="walmart", external_id=iid, title=name, availability=OUT_OF_STOCK,
                                  url=urljoin(BASE, it.get("canonicalUrl") or ""), seller="Marketplace",
                                  seller_type="marketplace_seller")
            found[iid or obs.url] = (w, obs)
        return found

    def check_walmart(self) -> None:
        cfg = self.s.stores.get("walmart") or {}
        base_urls = cfg.get("category_urls") or []
        n = int((self.s.raw.get("fastlane") or {}).get("walmart_pages", 3))
        pages = [b + ("" if i == 1 else f"?page={i}") for b in base_urls for i in range(1, n + 1)]
        found = self.walmart_find(self.walmart_items(pages))
        for iid, (w, obs) in found.items():
            key = f"walmart:{iid}"
            info = {"wanted": w.id, "store": "walmart", "origin": "categoria", "url": obs.url}

            def recheck(iid=iid):
                again = self.walmart_find(self.walmart_items(pages[:1] + [p for p in pages[1:]]))
                return again.get(iid, (None, None))[1]
            self.evaluate("walmart", key, info, w, obs, recheck)
        self._save()

    def fire(self, w: Wanted, obs: Observation, store_name: str, *, first_seen: bool, note: str | None) -> None:
        self.log(f"[carril] 🚨 {w.id} en {store_name}: {obs.availability} {obs.url}")
        self._tg(drop_html(w, obs, store_name, first_seen=first_seen, note=note), obs.url, level="drop")
        precio = f" · {money(obs.price)}" if obs.price else ""
        ntfy(self.topic, f"LOS QUIERO: {w.name}", f"{store_name}{precio}\nToca para comprar.", obs.url,
             machine={"id": w.id, "name": w.name, "store": obs.store_code, "url": obs.url,
                      "availability": obs.availability, "price": obs.price, "ts": time.time()}, log=self.log)

    def announce_start(self) -> None:
        if self.state.get("announced_start"):
            return
        by = {}
        for u, info in self.urls().items():
            by.setdefault(info["wanted"], set()).add(self.s.stores[info["store"]]["name"].split(" —")[0])
        if (self.s.stores.get("walmart") or {}).get("enabled"):
            for w in self.wanted:
                by.setdefault(w.id, set()).add("Walmart")
        lines = ["🎯 <b>Carril rápido ENCENDIDO</b>",
                 "Reviso tus productos LOS QUIERO cada 15–45 s, las 24 horas.", ""]
        for w in self.wanted:
            tiendas = ", ".join(sorted(by.get(w.id, []))) or "aún no lo encuentro en tiendas"
            lines.append(f"• <b>{esc(w.name)}</b>: {esc(tiendas)}")
        lines += ["", "Cuando haya stock te llega 🚨 aquí, push urgente al iPhone (ntfy) y se abre la compra asistida."]
        self._tg("\n".join(lines))
        self.state["announced_start"] = True
        self._save()

    def tick(self) -> None:
        self.rediscover()
        urls = self.urls()
        by_store: dict[str, dict] = {}
        for u, info in urls.items():
            by_store.setdefault(info["store"], {})[u] = info
        if "walmart" in self.intervals and (self.s.stores.get("walmart") or {}).get("enabled"):
            by_store["walmart"] = {}
        now = time.time()
        for code, us in by_store.items():
            if code not in self.intervals or now < self.backoff.get(code, 0) or now < self.next_due.get(code, 0):
                continue
            try:
                if code == "walmart":
                    self.check_walmart()
                else:
                    self.check_store(code, us)
                if self.fails.get(code):
                    self._tg(f"✅ {esc(self.s.stores[code]['name'].split(' —')[0])} volvió a responder; sigo vigilando.")
                self.fails[code] = 0
            except SourceBlocked as exc:
                n = self.fails.get(code, 0) + 1
                self.fails[code] = n
                wait = min(3600, 60 * 2 ** (n - 1))
                self.backoff[code] = time.time() + wait
                self.log(f"[carril] {code} bloqueó ({exc}); espero {wait // 60} min")
                if n == 1:
                    self._tg(f"⚠️ {esc(self.s.stores[code]['name'].split(' —')[0])} está bloqueando al servidor "
                             f"(antibot). No lo evado: reintento solo, cada vez más espaciado. Te aviso cuando vuelva.")
            except Exception as exc:
                self.log(f"[carril] {code} error: {type(exc).__name__}: {exc}")
            jitter = random.uniform(0.85, 1.15)
            self.next_due[code] = time.time() + self.intervals[code] * jitter

    def run_forever(self) -> None:
        self.log("🎯 Carril rápido corriendo. Ctrl+C para detener.")
        self.rediscover(force=not self.state.get("urls"))
        self.announce_start()
        while True:
            try:
                self.tick()
            except Exception:
                self.log(traceback.format_exc())
            time.sleep(2)

    def once(self) -> list[dict]:
        """Una pasada completa (para probar): descubre, revisa todo y devuelve el estado."""
        self.rediscover(force=True)
        urls = self.urls()
        by_store: dict[str, dict] = {}
        for u, info in urls.items():
            by_store.setdefault(info["store"], {})[u] = info
        rows = []
        if (self.s.stores.get("walmart") or {}).get("enabled"):
            cfg = self.s.stores["walmart"]
            n = int((self.s.raw.get("fastlane") or {}).get("walmart_pages", 3))
            pages = [b + ("" if i == 1 else f"?page={i}") for b in cfg.get("category_urls", []) for i in range(1, n + 1)]
            try:
                for iid, (w, obs) in self.walmart_find(self.walmart_items(pages)).items():
                    rows.append({"store": "walmart", "wanted": w.id, "url": obs.url, "availability": obs.availability,
                                 "price": obs.price, "title": obs.title, "seller_type": obs.seller_type})
            except Exception as exc:
                rows.append({"store": "walmart", "error": f"{type(exc).__name__}: {exc}"})
        for code, us in by_store.items():
            for u, info in us.items():
                try:
                    obs = self._check(code, u)
                except SourceBlocked as exc:
                    rows.append({"store": code, "wanted": info["wanted"], "url": u, "error": f"bloqueado: {exc}"})
                    continue
                except Exception as exc:
                    rows.append({"store": code, "wanted": info["wanted"], "url": u, "error": f"{type(exc).__name__}: {exc}"})
                    continue
                rows.append({"store": code, "wanted": info["wanted"], "url": u,
                             "availability": obs.availability if obs else None, "price": obs.price if obs else None,
                             "title": obs.title if obs else None, "seller_type": obs.seller_type if obs else None})
        return rows
