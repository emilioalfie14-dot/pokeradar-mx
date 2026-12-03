"""Mercado Libre — SOLO la Tienda Oficial de Pokémon (mercadolibre.com.mx/tienda/pokemon, official_store_id 1214).

Sin API ni cuenta: se lee la página pública de la tienda oficial, que robots.txt permite (solo bloquea
/tienda/*_id). Todo lo que aparece ahí lo vende la tienda oficial de la marca, así que nunca entran
revendedores. Se revisa con baja frecuencia (configurable; por defecto 1 vez al día)."""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup

from ..classify import is_pokemon_tcg
from ..models import UNKNOWN, MonitorResult, Observation
from .base import Monitor, parse_price


def parse_store_page(html: str, store_code: str, store_name: str = "Tienda oficial Pokémon") -> list[Observation]:
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for a in soup.select("a.poly-component__title"):
        title = " ".join(a.get_text(" ").split())
        href = a.get("href") or ""
        if not title or not href or not is_pokemon_tcg(title):
            continue
        q = parse_qs(urlparse(href).fragment.replace("&amp;", "&")) | parse_qs(urlparse(href).query)
        item = (q.get("wid") or [None])[0]
        if not item:
            m = re.search(r"item_id%3A(MLM\d+)|item_id:(MLM\d+)", href)
            item = (m.group(1) or m.group(2)) if m else None
        prod = re.search(r"/p/(MLM\d+)", href)
        ext = item or (prod.group(1) if prod else href.split("#")[0])
        if ext in seen:
            continue
        seen.add(ext)
        card = a.find_parent(class_=re.compile(r"poly-card\b")) or a.parent
        price = None
        amt = card.select_one(".poly-price__current .andes-money-amount") if card else None
        if amt is not None:
            m = re.search(r"([\d.,]+)\s*pesos", amt.get("aria-label", ""))
            price = parse_price(m.group(1)) if m else None
        img = card.select_one("img.poly-component__picture") if card else None
        out.append(Observation(
            # La portada muestra productos aunque estén agotados y Mercado Libre bloquea a robots en cada publicación,
            # así que NO se puede confirmar existencia: queda "sin confirmar" (no cuenta como disponible).
            store_code=store_code, external_id=ext, url=href.split("#")[0], title=title, availability=UNKNOWN,
            price=price, seller=store_name, seller_type="official_store",
            seller_reputation={"brand_official": True}, image_url=img.get("src") if img else None))
    return out


class MercadoLibreStoreMonitor(Monitor):
    method = "mercadolibre_store"

    def run(self) -> MonitorResult:
        res = MonitorResult(complete=False)   # la portada muestra carruseles, no todo el catálogo
        for url in self.cfg.get("store_urls", ["https://www.mercadolibre.com.mx/tienda/pokemon"]):
            r = self.client.get(url)
            r.raise_for_status()
            obs = parse_store_page(r.text, self.code)
            self.ctx.log(f"[mercadolibre] tienda oficial Pokémon: {len(obs)} productos TCG en {url}")
            res.observations += obs
        return res
