"""Interfaz común de monitores. Para agregar una tienda nueva: crea una clase que herede de Monitor,
regístrala en REGISTRY (monitors/__init__.py) y agrega la tienda en config/sources.yaml."""
from __future__ import annotations

import json
import re

from bs4 import BeautifulSoup

from ..http import SafeClient
from ..models import (AVAILABLE, COMING_SOON, OUT_OF_STOCK, PREORDER, UNKNOWN, MonitorResult)


class Monitor:
    method: str = ""

    def __init__(self, code: str, cfg: dict, client: SafeClient, ctx):
        self.code = code
        self.cfg = cfg
        self.client = client
        self.ctx = ctx          # acceso a keywords, expansiones, watch_urls, tokens

    def run(self) -> MonitorResult:  # pragma: no cover
        raise NotImplementedError


# --------- utilidades compartidas ---------
SCHEMA_AVAIL = {
    "instock": AVAILABLE, "instoreonly": AVAILABLE, "limitedavailability": AVAILABLE, "onlineonly": AVAILABLE,
    "outofstock": OUT_OF_STOCK, "soldout": OUT_OF_STOCK, "discontinued": OUT_OF_STOCK,
    "preorder": PREORDER, "presale": PREORDER, "backorder": PREORDER,
}


def schema_availability(value: str | None) -> str:
    if not value:
        return UNKNOWN
    key = value.rsplit("/", 1)[-1].lower()
    return SCHEMA_AVAIL.get(key, UNKNOWN)


def text_availability(text: str) -> str:
    t = text.lower()
    if re.search(r"preventa|pre-venta|pre-order|preorder", t):
        return PREORDER
    if re.search(r"pr[oó]ximamente|coming soon", t):
        return COMING_SOON
    if re.search(r"agotado|sin existencias|no disponible|sold out|out of stock", t):
        return OUT_OF_STOCK
    return UNKNOWN


def parse_price(v) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[^\d.,]", "", str(v))
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", "") if re.search(r",\d{3}$", s) else s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def extract_jsonld_products(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    out: list[dict] = []

    def walk(node):
        if isinstance(node, list):
            for n in node:
                walk(n)
        elif isinstance(node, dict):
            t = node.get("@type")
            types = t if isinstance(t, list) else [t]
            if "Product" in types or "ProductGroup" in types:
                out.append(node)
            for k in ("@graph", "mainEntity", "itemListElement", "item"):
                if k in node:
                    walk(node[k])

    for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            walk(json.loads(tag.string or tag.get_text() or "null"))
        except (json.JSONDecodeError, TypeError):
            continue
    return out


def meta_content(html: str, prop: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    tag = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
    return tag.get("content") if tag else None
