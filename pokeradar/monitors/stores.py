"""Monitores de tiendas: Shopify (Juguetibici), VTEX (Juguetron) y sitemap + JSON-LD (Liverpool,
Palacio de Hierro, Costco, y cualquier URL que agregues a mano)."""
from __future__ import annotations

import time
import xml.etree.ElementTree as ET

from ..classify import is_pokemon_tcg
from ..http import RobotsDisallowed, SourceBlocked
from ..models import AVAILABLE, OUT_OF_STOCK, MonitorResult, Observation
from .base import Monitor, extract_jsonld_products, meta_content, parse_price, schema_availability


# ======================================================================= Shopify
class ShopifyMonitor(Monitor):
    """Usa el endpoint público de catálogo de Shopify (/products.json), el mismo que usa la tienda.
    Da disponibilidad real por variante. Recorre todo el catálogo => detecta productos retirados."""
    method = "shopify"

    def run(self) -> MonitorResult:
        base = self.cfg["base_url"].rstrip("/")
        handle = self.cfg.get("collection_handle")
        path = f"/collections/{handle}/products.json" if handle else "/products.json"
        res = MonitorResult(complete=True)
        for page in range(1, int(self.cfg.get("max_pages", 40)) + 1):
            r = self.client.get(f"{base}{path}", params={"limit": 250, "page": page})
            r.raise_for_status()
            products = r.json().get("products", [])
            if not products:
                break
            for p in products:
                title = p.get("title", "")
                if not is_pokemon_tcg(f"{title} {p.get('vendor', '')} {p.get('product_type', '')}"):
                    continue
                img = (p.get("images") or [{}])[0].get("src")
                variants = p.get("variants") or []
                for v in variants:
                    vt = v.get("title") or ""
                    full = title if vt in ("", "Default Title") else f"{title} — {vt}"
                    res.observations.append(Observation(
                        store_code=self.code, external_id=f"{p['id']}:{v['id']}",
                        url=f"{base}/products/{p['handle']}" + (f"?variant={v['id']}" if len(variants) > 1 else ""),
                        title=full, availability=AVAILABLE if v.get("available") else OUT_OF_STOCK,
                        price=parse_price(v.get("price")), seller=self.cfg["name"], seller_type="first_party",
                        image_url=img, gtin=v.get("barcode") or None, sku=v.get("sku") or None))
            if len(products) < 250:
                break
        return res


# ======================================================================= VTEX
class VtexMonitor(Monitor):
    """API pública de catálogo de tiendas VTEX (/api/catalog_system/pub/products/search).
    Por búsqueda => no recorre todo el catálogo (complete=False)."""
    method = "vtex"

    def run(self) -> MonitorResult:
        base = self.cfg["base_url"].rstrip("/")
        res = MonitorResult(complete=False)
        seen = set()
        for kw in self.ctx.keywords():
            for start in range(0, int(self.cfg.get("max_results", 150)), 50):
                url = f"{base}/api/catalog_system/pub/products/search"
                r = self.client.get(url, params={"ft": kw, "_from": start, "_to": start + 49})
                if r.status_code == 404:
                    raise RuntimeError("La tienda no expone la API pública de VTEX (404). Usa method: sitemap_jsonld.")
                r.raise_for_status()
                items = r.json()
                for p in items:
                    res.observations += self._parse_product(p, base, seen)
                if len(items) < 50:
                    break
        return res

    def _parse_product(self, p: dict, base: str, seen: set) -> list[Observation]:
        title = p.get("productName", "")
        if not is_pokemon_tcg(f"{title} {p.get('brand', '')}"):
            return []
        out = []
        for it in p.get("items", []):
            ext = f"{p.get('productId')}:{it.get('itemId')}"
            if ext in seen:
                continue
            seen.add(ext)
            sellers = it.get("sellers") or [{}]
            s = next((x for x in sellers if x.get("sellerDefault")), sellers[0])
            offer = s.get("commertialOffer") or {}
            avail = AVAILABLE if offer.get("IsAvailable") or (offer.get("AvailableQuantity") or 0) > 0 else OUT_OF_STOCK
            sid = str(s.get("sellerId", "1"))
            link = p.get("link") or f"{base}/{p.get('linkText', '')}/p"
            out.append(Observation(
                store_code=self.code, external_id=ext, url=link, title=title, availability=avail,
                price=parse_price(offer.get("Price")) or None, seller=s.get("sellerName") or self.cfg["name"],
                seller_type="first_party" if sid == "1" else "marketplace_seller",
                image_url=((it.get("images") or [{}])[0]).get("imageUrl"), gtin=it.get("ean") or None))
        return out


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
