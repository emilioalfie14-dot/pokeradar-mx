"""Monitores construidos sobre lo que cada tienda expone realmente (verificado el 1-dic-2026 desde GitHub Actions):

- Juguetron: plataforma VTEX; API pública de catálogo. Acepta búsquedas de UNA palabra ("pokemon");
  con varias palabras responde 400. Vendedor "1" = la propia tienda.
- Costco: SAP Commerce (Spartacus); API pública OCC en /rest/v2/mexico/products/search.
- Liverpool: la página de búsqueda /tienda?s=... trae los resultados incrustados (records) con la lista de
  vendedores de cada producto; solo se toman los que vende "liverpool".
"""
from __future__ import annotations

import json
import re

from ..classify import is_pokemon_tcg, norm
from ..models import AVAILABLE, OUT_OF_STOCK, PREORDER, UNKNOWN, MonitorResult, Observation
from .base import Monitor, parse_price


# ======================================================================= Juguetron (VTEX)
class VtexMonitor(Monitor):
    method = "vtex"

    def run(self) -> MonitorResult:
        base = self.cfg["base_url"].rstrip("/")
        res = MonitorResult(complete=True)
        seen: set[str] = set()
        for q in self.cfg.get("queries", ["pokemon"]):
            for start in range(0, int(self.cfg.get("max_results", 500)), 50):
                r = self.client.get(f"{base}/api/catalog_system/pub/products/search",
                                    params={"ft": q, "_from": start, "_to": start + 49})
                if r.status_code == 400:          # fin de resultados o búsqueda no aceptada
                    if start == 0:
                        res.complete = False
                    break
                r.raise_for_status()
                items = r.json()
                for p in items:
                    res.observations += self.parse_product(p, base, seen)
                total = re.search(r"/(\d+)$", r.headers.get("resources", ""))
                if len(items) < 50 or (total and start + 50 >= int(total.group(1))):
                    break
        return res

    def parse_product(self, p: dict, base: str, seen: set) -> list[Observation]:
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
            qty = offer.get("AvailableQuantity") or 0
            avail = AVAILABLE if qty > 0 or (offer.get("IsAvailable") and qty is None) else OUT_OF_STOCK
            sid = str(s.get("sellerId", "1"))
            out.append(Observation(
                store_code=self.code, external_id=ext, url=p.get("link") or f"{base}/{p.get('linkText', '')}/p",
                title=title, availability=avail, price=parse_price(offer.get("Price")) or None,
                seller=self.cfg["name"] if sid == "1" else (s.get("sellerName") or sid),
                seller_type="first_party" if sid == "1" else "marketplace_seller",
                image_url=((it.get("images") or [{}])[0]).get("imageUrl"), gtin=it.get("ean") or None))
        return out


# ======================================================================= Costco (SAP OCC)
COSTCO_STOCK = {"instock": AVAILABLE, "lowstock": AVAILABLE, "outofstock": OUT_OF_STOCK}


class CostcoMonitor(Monitor):
    method = "costco_occ"

    def run(self) -> MonitorResult:
        base = self.cfg.get("base_url", "https://www.costco.com.mx").rstrip("/")
        site = self.cfg.get("base_site", "mexico")
        res = MonitorResult(complete=True)
        for q in self.cfg.get("queries", ["pokemon"]):
            page, pages = 0, 1
            while page < pages and page < 10:
                r = self.client.get(f"{base}/rest/v2/{site}/products/search",
                                    params={"query": q, "pageSize": 100, "currentPage": page, "fields": "FULL"})
                r.raise_for_status()
                j = r.json()
                pages = (j.get("pagination") or {}).get("totalPages", 1)
                for p in j.get("products", []):
                    obs = self.parse_product(p, base)
                    if obs:
                        res.observations.append(obs)
                page += 1
        return res

    def parse_product(self, p: dict, base: str) -> Observation | None:
        name = p.get("name", "")
        if not is_pokemon_tcg(name):
            return None
        stock = norm((p.get("stock") or {}).get("stockLevelStatus", "")).replace(" ", "")
        avail = COSTCO_STOCK.get(stock, OUT_OF_STOCK if stock else AVAILABLE)
        if p.get("availableForPreorder"):
            avail = PREORDER
        price = (p.get("price") or p.get("basePrice") or {}).get("value")
        imgs = p.get("images") or []
        return Observation(store_code=self.code, external_id=str(p.get("code")), url=base + (p.get("url") or ""),
                           title=name, availability=avail, price=price, seller="Costco México",
                           seller_type="first_party", image_url=(imgs[0].get("url") if imgs else None))


# ======================================================================= Liverpool (búsqueda)
def extract_records(html: str) -> tuple[list[dict], int | None]:
    """Saca el arreglo `records` que Liverpool incrusta en la página (payload de Next.js)."""
    chunks = []
    for m in re.finditer(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', html):
        try:
            chunks.append(json.loads(f'"{m.group(1)}"'))
        except json.JSONDecodeError:
            continue
    text = "".join(chunks) if chunks else html.replace('\\"', '"')
    i = text.find('"records":[')
    if i < 0:
        return [], None
    try:
        records, _ = json.JSONDecoder().raw_decode(text[i + len('"records":'):])
    except json.JSONDecodeError:
        return [], None
    total = re.search(r'"totalRecordCount":(\d+)', text[i:i + 200000])
    return records, int(total.group(1)) if total else None


def slugify(text: str) -> str:
    return re.sub(r"\s+", "-", norm(text).replace("&", "")).strip("-") or "producto"


class LiverpoolMonitor(Monitor):
    """Liverpool no muestra disponibilidad en la búsqueda: un producto vendido por Liverpool que aparece
    en resultados se considera disponible; si deja de aparecer en 2 revisiones completas se marca retirado
    y, si vuelve, se avisa como RESTOCK."""
    method = "liverpool_search"

    def run(self) -> MonitorResult:
        base = "https://www.liverpool.com.mx"
        res = MonitorResult(complete=True)
        seen = set()
        for q in self.cfg.get("queries", ["pokemon tcg"]):
            records, total, page = [], None, 1
            while page <= int(self.cfg.get("max_pages", 4)):
                path = "/tienda" if page == 1 else f"/tienda/page-{page}"
                r = self.client.get(f"{base}{path}", params={"s": q})
                if r.status_code == 404:      # Liverpool a veces responde 404 a una búsqueda: se salta esa vuelta
                    self.ctx.log(f"[liverpool] búsqueda '{q}' respondió 404; se intenta en la siguiente vuelta")
                    res.complete = False
                    break
                r.raise_for_status()
                recs, tot = extract_records(r.text)
                total = total or tot
                records += recs
                if not recs or total is None or len(records) >= total:
                    break
                page += 1
            self.ctx.log(f"[liverpool] '{q}': {len(records)} resultados de {total}")
            if total is None or total > len(records):
                res.complete = False
            for rec in records:
                obs = self.parse_record(rec, base)
                if obs and obs.external_id not in seen:
                    seen.add(obs.external_id)
                    res.observations.append(obs)
        # Confirmar existencias reales SOLO de lo que vende Liverpool (pocas páginas por vuelta).
        for obs in [o for o in res.observations if o.seller_type == "first_party"][: int(self.cfg.get("max_pdp_checks", 25))]:
            try:
                r = self.client.get(obs.url)
                if r.status_code == 200:
                    obs.availability = self.pdp_availability(r.text)
                elif r.status_code == 404:
                    obs.availability = OUT_OF_STOCK
            except Exception as exc:
                self.ctx.log(f"[liverpool] no pude confirmar {obs.external_id}: {exc}")
        return res

    @staticmethod
    def pdp_availability(html: str) -> str:
        t = html.replace('\\"', '"')
        m = re.search(r'"inventoryStatus":\s*(true|false)', t)
        if m:
            return AVAILABLE if m.group(1) == "true" else OUT_OF_STOCK
        return AVAILABLE if "Agregar a mi bolsa" in t else UNKNOWN

    def parse_record(self, rec: dict, base: str) -> Observation | None:
        title = rec.get("title", "")
        brand = rec.get("brand", "")
        if not is_pokemon_tcg(f"{title} {brand}"):
            return None
        sellers = [norm(s) for s in rec.get("seller") or []]
        first_party = "liverpool" in sellers
        price = (rec.get("priceInfo") or {}).get("promoPrice", {}).get("price") or (rec.get("priceInfo") or {}).get("salePrice")
        img = None
        for v in rec.get("variantsColor") or []:
            g = v.get("galleryContent") or []
            if g:
                img = g[0].get("url"); break
        pid = str(rec.get("productId"))
        name = title if "pokemon" in norm(title) else f"Pokémon {title}"
        return Observation(store_code=self.code, external_id=pid, url=f"{base}/tienda/pdp/{slugify(title)}/{pid}",
                           title=name, availability=AVAILABLE, price=parse_price(price),
                           seller="Liverpool" if first_party else ", ".join(rec.get("seller") or []),
                           seller_type="first_party" if first_party else "marketplace_seller", image_url=img)


# ======================================================================= Soriana (Salesforce Commerce Cloud)
class SorianaMonitor(Monitor):
    """Buscador público de soriana.com (/buscar?q=), permitido por su robots.txt. Cada producto trae precio y
    botón de compra; si el botón está deshabilitado o dice 'Agotado', no hay existencias.
    robots.txt prohíbe paginar (/*start), por eso se usan varias búsquedas específicas."""
    method = "soriana_search"

    def run(self) -> MonitorResult:
        from bs4 import BeautifulSoup
        base = "https://www.soriana.com"
        res = MonitorResult(complete=False)
        seen: set[str] = set()
        for q in self.cfg.get("queries", ["pokemon tcg"]):
            r = self.client.get(f"{base}/buscar", params={"q": q})
            r.raise_for_status()
            for tile in BeautifulSoup(r.text, "html.parser").select(".product-tile"):
                obs = self.parse_tile(tile, base)
                if obs and obs.external_id not in seen:
                    seen.add(obs.external_id)
                    res.observations.append(obs)
        return res

    def parse_tile(self, tile, base: str) -> Observation | None:
        a = tile.select_one("a[href$='.html']")
        img = tile.select_one("img[alt]")
        title = (img.get("alt") if img else "") or (a.get_text(" ").strip() if a else "")
        if not a or not is_pokemon_tcg(title):
            return None
        m = re.search(r"/(\d+)\.html", a["href"])
        pid = tile.get("data-pid") or (m.group(1) if m else a["href"])
        price_el = tile.select_one(".price-pdp[value]")
        price = parse_price(price_el.get("value")) if price_el else None
        btn = tile.select_one("button[class*=add-to-cart]")
        text = tile.get_text(" ").lower()
        sold_out = "agotado" in text or (btn is not None and btn.get("disabled") is not None)
        seller = re.search(r"vendido por\s+([^\n]+)", text)
        third = bool(seller) and "soriana" not in seller.group(1)
        image = img.get("data-src") or img.get("src") if img else None
        return Observation(store_code=self.code, external_id=str(pid), url=base + a["href"] if a["href"].startswith("/") else a["href"],
                           title=title, availability=OUT_OF_STOCK if sold_out else AVAILABLE, price=price,
                           seller=seller.group(1).strip() if third else "Soriana",
                           seller_type="marketplace_seller" if third else "first_party",
                           image_url=image if image and not image.startswith("data:") else None)
