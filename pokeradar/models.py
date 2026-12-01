"""Formato común al que cada monitor normaliza sus datos."""
from __future__ import annotations

from dataclasses import dataclass, field

AVAILABLE = "available"
OUT_OF_STOCK = "out_of_stock"
PREORDER = "preorder"
COMING_SOON = "coming_soon"
REMOVED = "removed"
UNKNOWN = "unknown"

BUYABLE = {AVAILABLE, PREORDER}


@dataclass
class Observation:
    """Una lectura de un listado en una tienda, en un momento dado."""
    store_code: str
    external_id: str
    url: str
    title: str
    availability: str = UNKNOWN
    price: float | None = None
    currency: str = "MXN"
    shipping_cost: float | None = None
    seller: str | None = None
    seller_type: str = "unknown"      # first_party | official_store | marketplace_seller | unknown
    seller_reputation: dict = field(default_factory=dict)
    image_url: str | None = None
    gtin: str | None = None
    sku: str | None = None


@dataclass
class Announcement:
    title: str
    official_url: str
    announcement_date: str | None = None
    expansion: str | None = None
    release_date: str | None = None
    products: list[str] = field(default_factory=list)


@dataclass
class MonitorResult:
    observations: list[Observation] = field(default_factory=list)
    announcements: list[Announcement] = field(default_factory=list)
    # True si la corrida recorrió TODO el catálogo relevante (permite detectar productos retirados).
    complete: bool = False
    discovered_urls: list[str] = field(default_factory=list)
