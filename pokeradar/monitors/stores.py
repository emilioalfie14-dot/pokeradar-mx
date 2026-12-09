"""Monitores de tiendas: Shopify (Juguetibici), VTEX (Juguetron) y sitemap + JSON-LD (Liverpool,
Palacio de Hierro, Costco, y cualquier URL que agregues a mano)."""
from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET

from ..classify import is_pokemon_tcg
from ..http import RobotsDisallowed, SourceBlocked
from ..models import AVAILABLE, OUT_OF_STOCK, PREORDER, UNKNOWN, MonitorResult, Observation
from .base import Monitor, extract_jsonld_products, meta_content, parse_price, schema_availability


OTHER_TCG = re.compile(r"magic|digimon|one piece|lorcana|yu-?gi-?oh|dragon ball|flesh and blood|star wars|weiss")

# ======================================================================= Shopify
class ShopifyMonitor(Monitor):
    """Usa el endpoint público de catálogo de Shopify (/products.json), el mismo que usa la tienda.
    Da disponibilidad real por variante. Recorre todo el catálogo => detecta productos retirados."""
    method = "shopify"

    def run(self) -> MonitorResult:
        base = self.cfg["base_url"].rstrip("/")
        handles = self.cfg.get("collection_handles") or ([self.cfg["collection_handle"]] if self.cfg.get("collection_handle") else [None])
        res = MonitorResult(complete=True)
        seen: set[str] = set()
        for handle in handles:
            path = f"/collections/{handle}/products.json" if handle else "/products.json"
            self._scan(base, path, res, seen)
        return res

    def _scan(self, base: str, path: str, res: MonitorResult, seen: set) -> None:
        for page in range(1, int(self.cfg.get("max_pages", 40)) + 1):
            r = self.client.get(f"{base}{path}", params={"limit": 250, "page": page})
            r.raise_for_status()
            products = r.json().get("products", [])
            if not products:
                break
            for p in products:
                title = p.get("title", "")
                ctx = f"{title} {p.get('vendor', '')} {p.get('product_type', '')} {' '.join(p.get('tags', []) if isinstance(p.get('tags'), list) else [str(p.get('tags', ''))])}"
                if self.cfg.get("assume_pokemon") and not OTHER_TCG.search(ctx.lower()) and "pok" not in title.lower():
                    title = f"Pokémon TCG {title}"   # colecciones solo de Pokémon cuyos títulos no lo dicen
                if not is_pokemon_tcg(f"{title} {ctx}"):
                    continue
                img = (p.get("images") or [{}])[0].get("src")
                variants = p.get("variants") or []
                for v in variants:
                    if f"{p['id']}:{v['id']}" in seen:
                        continue
                    seen.add(f"{p['id']}:{v['id']}")
                    vt = v.get("title") or ""
                    full = title if vt in ("", "Default Title") else f"{title} — {vt}"
                    res.observations.append(Observation(
                        store_code=self.code, external_id=f"{p['id']}:{v['id']}",
                        url=f"{base}/products/{p['handle']}" + (f"?variant={v['id']}" if len(variants) > 1 else ""),
                        title=full, availability=AVAILABLE if v.get("available") else OUT_OF_STOCK,
                        price=parse_price(v.get("price")), seller=self.cfg["name"],
                        seller_type="reseller" if self.cfg.get("reseller") else "first_party",
                        image_url=img, gtin=v.get("barcode") or None, sku=v.get("sku") or None))
            if len(products) < 250:
                break


# ======================================================================= Sitemap + JSON-LD
class SitemapJsonLdMonitor(Monitor):
    """1) Descubre páginas de producto nuevas comparando el sitemap oficial de la tienda.
       2) Revisa cada página vigilada leyendo sus datos estructurados (schema.org Product / JSON-LD),
          que la tienda publica precisamente para que los lean buscadores y agregadores.
    Respeta robots.txt; si la tienda bloquea, la fuente queda marcada 'blocked' y no se insiste."""
    method = "sitemap_jsonld"

    def run(self) -> MonitorResult:
        res = MonitorResult(complete=False)
        if self._sitemap_due():
            try:
                res.discovered_urls = self.discover()
                self.ctx.kv_set(f"sitemap_last:{self.code}", time.time())
            except (RobotsDisallowed, SourceBlocked) as exc:
                self.ctx.log(f"[{self.code}] sitemap no disponible: {exc}")
        urls = list(dict.fromkeys(self.ctx.watch_urls(self.code) + res.discovered_urls))
        for url in urls[: int(self.cfg.get("max_urls_per_run", 60))]:
            try:
                r = self.client.get(url)
            except RobotsDisallowed:
                self.ctx.log(f"[{self.code}] robots.txt no permite {url}")
                continue
            if r.status_code == 404:
                self.ctx.unwatch(url)
                continue
            if r.status_code != 200:
                continue
            obs = self.parse_page(r.text, url)
            if obs is None:
                continue
            if not is_pokemon_tcg(obs.title):
                self.ctx.unwatch(url)          # p. ej. peluches que coincidieron con 'pokemon'
                continue
            res.observations.append(obs)
        return res

    def _sitemap_due(self) -> bool:
        last = self.ctx.kv_get(f"sitemap_last:{self.code}", 0)
        return time.time() - last >= float(self.cfg.get("sitemap_interval_hours", 6)) * 3600

    def discover(self) -> list[str]:
        must = [m.lower() for m in self.cfg.get("url_must_contain", ["pokemon"])]
        found, queue, fetched = [], list(self.cfg.get("sitemaps", [])), 0
        while queue and fetched < int(self.cfg.get("max_sitemap_files", 30)):
            sm = queue.pop(0)
            r = self.client.get(sm)
            fetched += 1
            if r.status_code != 200:
                continue
            try:
                root = ET.fromstring(r.content)
            except ET.ParseError:
                continue
            ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
            for loc in root.findall(".//s:sitemap/s:loc", ns):
                queue.append(loc.text.strip())
            for loc in root.findall(".//s:url/s:loc", ns):
                u = loc.text.strip()
                if all(m in u.lower() for m in must):
                    found.append(u)
        return found

    def parse_page(self, html: str, url: str) -> Observation | None:
        prods = extract_jsonld_products(html)
        if prods:
            p = prods[0]
            offers = p.get("offers") or {}
            if isinstance(offers, list):
                offers = offers[0] if offers else {}
            if offers.get("@type") == "AggregateOffer":
                price = parse_price(offers.get("lowPrice") or offers.get("price"))
            else:
                price = parse_price(offers.get("price"))
            seller = offers.get("seller")
            seller_name = seller.get("name") if isinstance(seller, dict) else None
            img = p.get("image")
            img = img[0] if isinstance(img, list) and img else (img.get("url") if isinstance(img, dict) else img)
            gtin = next((str(p[k]) for k in ("gtin13", "gtin12", "gtin14", "gtin8", "gtin") if p.get(k)), None)
            third = bool(seller_name) and self.cfg["name"].split()[0].lower() not in seller_name.lower()
            return Observation(
                store_code=self.code, external_id=str(p.get("sku") or p.get("productID") or url), url=url,
                title=p.get("name") or "", availability=schema_availability(offers.get("availability")),
                price=price, currency=offers.get("priceCurrency") or "MXN", seller=seller_name or self.cfg["name"],
                seller_type="marketplace_seller" if third else "first_party", image_url=img, gtin=gtin,
                sku=p.get("sku"))
        # Respaldo: metadatos Open Graph (sin disponibilidad confiable => 'unknown', no dispara alertas).
        title = meta_content(html, "og:title")
        if not title:
            return None
        avail = schema_availability(meta_content(html, "product:availability") or meta_content(html, "og:availability"))
        return Observation(store_code=self.code, external_id=url, url=url, title=title, availability=avail,
                           price=parse_price(meta_content(html, "product:price:amount")),
                           seller=self.cfg["name"], seller_type="first_party",
                           image_url=meta_content(html, "og:image"))


# ======================================================================= Gameplanet
GP_TCG_SLUG = re.compile(r"trading-card|tcg|\bjcc\b|elite|etb|booster|sobre|bundle|coleccion|collection|premium|"
                         r"\blata\b|\btin\b|blister|display|mazo|deck|caja", re.I)


class GameplanetMonitor(SitemapJsonLdMonitor):
    """Gameplanet (gameplanet.com): descubre productos Pokémon TCG en su sitemap oficial y revisa CADA página
    en cada vuelta (sin rotar, para que nada se marque como 'retirado' por no haberlo visitado).
    Su robots.txt permite páginas de producto y sitemap; prohíbe /api/, /s/ (buscador), /cart, /checkout:
    esas rutas no se tocan.
    Disponibilidad: 1) JSON-LD schema.org; 2) campo availableForSale del producto; 3) texto del botón
    (Agregar al carrito / Preventa / Agotado). Si nada es claro => 'unknown' (no dispara alertas)."""
    method = "gameplanet"

    def run(self) -> MonitorResult:
        res = MonitorResult(complete=False)
        if self._sitemap_due():
            try:
                found = self.discover()
                res.discovered_urls = [u for u in found if GP_TCG_SLUG.search(u.rsplit("/", 2)[-2] if u.endswith("/") else u.rsplit("/", 1)[-1])]
                self.ctx.kv_set(f"sitemap_last:{self.code}", time.time())
            except (RobotsDisallowed, SourceBlocked) as exc:
                self.ctx.log(f"[{self.code}] sitemap no disponible: {exc}")
        # Lo recién descubierto primero (preventas nuevas), luego lo ya vigilado.
        urls = list(dict.fromkeys(res.discovered_urls + self.ctx.watch_urls(self.code)))
        how = {"jsonld": 0, "availableForSale": 0, "boton": 0, "sin_dato": 0}
        for url in urls[: int(self.cfg.get("max_urls_per_run", 200))]:
            try:
                r = self.client.get(url)
            except RobotsDisallowed:
                continue
            if r.status_code in (404, 410):
                self.ctx.unwatch(url)
                continue
            if r.status_code != 200:
                continue
            obs, method = self.parse_gameplanet(r.text, str(r.url) if r.url else url)
            if obs is None or not is_pokemon_tcg(obs.title):
                self.ctx.unwatch(url)
                continue
            how[method] += 1
            self._debug(r.text, url, method, obs)
            res.observations.append(obs)
        self.ctx.log(f"[{self.code}] {len(res.observations)} productos TCG · disponibilidad leída por: {how}")
        return res

    _dbg: dict = {}

    def _debug(self, html: str, url: str, method: str, obs) -> None:
        """Diagnóstico temporal (GP_DEBUG=1): muestra en el log qué trae la página sobre existencias."""
        import os
        if not os.getenv("GP_DEBUG") or self._dbg.get(method, 0) >= 3:
            return
        self._dbg[method] = self._dbg.get(method, 0) + 1
        self.ctx.log(f"[gp-debug] {method} -> {obs.availability} | {url} | {len(html)} bytes")
        for p in extract_jsonld_products(html)[:1]:
            self.ctx.log(f"[gp-debug] jsonld offers: {str(p.get('offers'))[:400]}")
        hosts = sorted(set(re.findall(r"https?://([a-z0-9.-]+)", html)))
        self.ctx.log(f"[gp-debug]   hosts: {hosts[:40]}")
        pats = [r"inventory_quantity", r"manage_inventory", r"allow_backorder", r"stock_location", r"sales_channel",
                r"publishable", r"pk_[a-z0-9]{8}", r"in_stock|inStock|is_available|isAvailable|available_qty|stock_qty",
                r"Cargando disponibilidad", r"/api/[a-z0-9/_-]+", r"/store/[a-z0-9/_-]+", r"variants"]
        sku = (obs.sku or "")[-8:]
        if sku:
            pats.append(re.escape(sku))
        for p in pats:
            ms = list(re.finditer(p, html, re.I))
            self.ctx.log(f"[gp-debug]   '{p}': {len(ms)} coincidencias")
            for m in ms[:3]:
                frag = re.sub(r"\s+", " ", html[max(0, m.start() - 200): m.end() + 250])
                self.ctx.log(f"[gp-debug]     …{frag}…")

    AVAILABLE_FOR_SALE = re.compile(r'\\?"availableForSale\\?"\s*:\s*(true|false)')
    BTN = re.compile(r"<button[^>]*>(.*?)</button>", re.I | re.S)

    @classmethod
    def button_availability(cls, html: str) -> str:
        labels = " | ".join(re.sub(r"<[^>]+>", " ", b) for b in cls.BTN.findall(html)).lower()
        if re.search(r"pre-?venta|apartar|reservar", labels):
            return PREORDER
        if re.search(r"agregar al carrito|añadir al carrito|agregar a la bolsa|comprar ahora", labels):
            return AVAILABLE
        if re.search(r"agotado|sin existencias|no disponible|av[ií]same|notificarme", labels):
            return OUT_OF_STOCK
        return UNKNOWN

    def parse_gameplanet(self, html: str, url: str) -> tuple[Observation | None, str]:
        obs = self.parse_page(html, url)
        if obs is None:
            return None, "sin_dato"
        obs.seller, obs.seller_type = self.cfg["name"], "first_party"     # Gameplanet vende directo, sin marketplace
        if obs.availability != UNKNOWN:
            return obs, "jsonld"
        m = self.AVAILABLE_FOR_SALE.search(html)
        if m:
            obs.availability = AVAILABLE if m.group(1) == "true" else OUT_OF_STOCK
            if self.button_availability(html) == PREORDER:
                obs.availability = PREORDER
            return obs, "availableForSale"
        obs.availability = self.button_availability(html)
        return obs, "boton" if obs.availability != UNKNOWN else "sin_dato"
