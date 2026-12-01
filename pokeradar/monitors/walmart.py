"""Walmart México — SOLO productos vendidos directamente por Walmart (no Marketplace).

Método: la página de categoría Pokémon TCG (/c/...) y páginas de producto (/ip/...), que el robots.txt de
walmart.com.mx NO prohíbe (solo bloquea /cart, /checkout, /search, /account, etc.). Se leen los datos que la
propia página trae incrustados (__NEXT_DATA__ / JSON-LD) a baja frecuencia.

Walmart usa protección antibot. Si responde con CAPTCHA o 403, el radar NO intenta evadirlo: marca la fuente
como 'blocked' en el dashboard y reintenta más tarde con espera creciente."""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..classify import is_pokemon_tcg
from ..models import AVAILABLE, OUT_OF_STOCK, PREORDER, UNKNOWN, MonitorResult, Observation
from .base import Monitor, extract_jsonld_products, parse_price, schema_availability

BASE = "https://www.walmart.com.mx"
AVAIL_MAP = {"IN_STOCK": AVAILABLE, "AVAILABLE": AVAILABLE, "OUT_OF_STOCK": OUT_OF_STOCK,
             "NOT_AVAILABLE": OUT_OF_STOCK, "UNAVAILABLE": OUT_OF_STOCK, "PRE_ORDER": PREORDER, "PREORDER": PREORDER}


def is_walmart_first_party(seller_name: str | None, seller_type: str | None = None) -> bool:
    if seller_type and seller_type.upper() in ("INTERNAL", "1P", "FIRST_PARTY"):
        return True
    return bool(seller_name) and re.fullmatch(r"\s*walmart(\.com\.mx| m[eé]xico| supercenter)?\s*", seller_name, re.I) is not None


def _first(d: dict, *paths):
    for path in paths:
        cur = d
        for k in path.split("."):
            cur = cur.get(k) if isinstance(cur, dict) else None
            if cur is None:
                break
        if cur not in (None, "", []):
            return cur
    return None


def items_from_next_data(html: str) -> list[dict]:
    """Recorre el JSON incrustado de la página y devuelve los objetos que parecen productos."""
    soup = BeautifulSoup(html, "html.parser")
    tag = soup.find("script", id="__NEXT_DATA__")
    if not tag:
        return []
    try:
        data = json.loads(tag.string or "")
    except json.JSONDecodeError:
        return []
    out, seen = [], set()

    def walk(node):
        if isinstance(node, dict):
            name = node.get("name") or node.get("productName")
            url = node.get("canonicalUrl") or node.get("productUrl")
            if isinstance(name, str) and isinstance(url, str) and ("/ip/" in url or "usItemId" in node):
                key = node.get("usItemId") or node.get("id") or url
                if key not in seen:
                    seen.add(key)
                    out.append(node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    return out


def obs_from_item(code: str, it: dict) -> tuple[Observation | None, str]:
    """Devuelve (observación, motivo). La observación es None si no es venta directa de Walmart."""
    name = it.get("name") or it.get("productName") or ""
    url = urljoin(BASE, it.get("canonicalUrl") or it.get("productUrl") or "")
    seller = _first(it, "sellerName", "seller.name", "sellerDisplayName", "offer.sellerName")
    stype = _first(it, "sellerType", "seller.type")
    if not is_walmart_first_party(seller, stype):
        return None, "marketplace" if seller else "sin_vendedor"
    status = _first(it, "availabilityStatusV2.value", "availabilityStatus", "availabilityStatusDisplayValue")
    avail = AVAIL_MAP.get(str(status).upper().replace(" ", "_"), UNKNOWN) if status else UNKNOWN
    if avail == UNKNOWN and it.get("isOutOfStock") is not None:
        avail = OUT_OF_STOCK if it["isOutOfStock"] else AVAILABLE
    if _first(it, "isPreOrder", "preOrder.isPreOrder"):
        avail = PREORDER
    price = parse_price(_first(it, "priceInfo.currentPrice.price", "priceInfo.linePrice", "price", "currentPrice"))
    ext = str(it.get("usItemId") or it.get("id") or url)
    return Observation(store_code=code, external_id=ext, url=url, title=name, availability=avail, price=price,
                       seller="Walmart", seller_type="first_party",
                       image_url=_first(it, "imageInfo.thumbnailUrl", "image", "thumbnailUrl")), "ok"


class WalmartMonitor(Monitor):
    method = "walmart_first_party"

    def run(self) -> MonitorResult:
        res = MonitorResult(complete=False)
        skipped = {"marketplace": 0, "sin_vendedor": 0}
        for url in self.cfg.get("category_urls", []):
            r = self.client.get(url)
            r.raise_for_status()
            for it in items_from_next_data(r.text):
                if not is_pokemon_tcg(it.get("name") or it.get("productName") or ""):
                    continue
                obs, why = obs_from_item(self.code, it)
                if obs:
                    res.observations.append(obs)
                else:
                    skipped[why] += 1
        # Páginas de producto vigiladas (las que agregues en el dashboard)
        for url in self.ctx.watch_urls(self.code):
            r = self.client.get(url)
            if r.status_code != 200:
                continue
            items = items_from_next_data(r.text)
            obs, why = (obs_from_item(self.code, items[0]) if items else (None, "sin_vendedor"))
            if obs is None and why == "sin_vendedor":
                obs = self._from_jsonld(r.text, url)
            if obs:
                res.observations.append(obs)
            else:
                skipped[why] += 1
        self.ctx.log(f"[walmart] directos de Walmart: {len(res.observations)} · descartados de Marketplace: "
                     f"{skipped['marketplace']} · sin vendedor identificable: {skipped['sin_vendedor']}")
        return res

    def _from_jsonld(self, html: str, url: str) -> Observation | None:
        prods = extract_jsonld_products(html)
        if not prods:
            return None
        p = prods[0]
        offers = p.get("offers") or {}
        offers = offers[0] if isinstance(offers, list) and offers else offers
        seller = offers.get("seller", {}).get("name") if isinstance(offers.get("seller"), dict) else None
        if not is_walmart_first_party(seller):
            return None
        return Observation(store_code=self.code, external_id=str(p.get("sku") or url), url=url, title=p.get("name", ""),
                           availability=schema_availability(offers.get("availability")),
                           price=parse_price(offers.get("price")), seller="Walmart", seller_type="first_party")
