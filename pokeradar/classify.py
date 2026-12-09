"""Clasificación de productos: ¿es TCG?, categoría, prioridad, expansión, llave de deduplicación,
y calificación de vendedores (A–E)."""
from __future__ import annotations

import re
import statistics
import unicodedata


def norm(text: str) -> str:
    text = (text or "").replace("—", " ").replace("–", " ")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9& ]+", " ", text).strip()


# (categoría, prioridad, patrones) — el orden importa: lo más específico primero.
CATEGORIES = [
    ("ultra_premium_collection", "P0", [r"ultra premium", r"ultra-premium", r"\bupc\b"]),
    ("booster_box", "P1", [r"booster box", r"booster display", r"display de sobres", r"caja de 36 sobres",
                           r"36 (sobres|booster)", r"caja de sobres"]),
    ("booster_bundle", "P1", [r"booster bundle", r"paquete de 6 sobres", r"6 sobres", r"\bbundle\b"]),
    ("elite_trainer_box", "P2", [r"elite trainer", r"\betb\b", r"entrenador elite", r"caja de entrenador",
                                 r"trading card game\b.*\belite\b"]),
    # Productos chicos: se revisan ANTES de "colección/caja" para que un blister no cuente como caja especial.
    ("blister", "P3", [r"blister", r"checklane", r"3 pack", r"3 sobres", r"three booster"]),
    ("tin", "P3", [r"\btins?\b", r"\blata\b"]),
    ("multipack", "P3", [r"multipack", r"multi pack", r"paquete multiple"]),
    ("collection_box", "P2", [r"premium collection", r"coleccion", r"collection", r"box\b", r"caja"]),
    ("booster_pack", "P3", [r"booster pack", r"\bsobre\b", r"sobre individual", r"booster\b"]),
]
SMALL = {"blister", "tin", "multipack", "booster_pack"}

ANNIVERSARY = [r"30th", r"30 aniversario", r"aniversario", r"anniversary", r"celebrations", r"conmemorativ",
               r"edicion limitada", r"limited edition", r"exclusiv"]

TCG_MARKERS = [r"\btcg\b", r"\bjcc\b", r"trading card", r"juego de cartas", r"cartas coleccionables", r"booster",
               r"elite trainer", r"entrenador elite", r"sobres?\b", r"\betb\b", r"cartas", r"\bex\b",
               r"premium collection", r"collection box", r"\btins?\b", r"battle deck", r"build (&|and) battle"]

NOT_TCG = [r"peluche", r"plush", r"figura", r"funko", r"videojuego", r"nintendo switch", r"lego", r"mega (bloks|construx)",
           r"mochila", r"playera", r"disfraz", r"lonchera", r"pijama", r"protector(es)? de cartas", r"sleeves",
           r"carpeta", r"binder", r"album",
           # publicaciones de revendedores que no son el producto a precio real
           r"apartado", r"anticipo", r"apertura", r"en vivo", r"\bcase\b", r"mayoreo", r"\bbulk\b", r"aleatori",
           r"\bmicas?\b", r"\bpines?\b", r"\blote\b"]

# Ediciones asiáticas: producto y precio distintos al retail de México; no cuentan como oferta.
ASIAN_EDITION = [r"\bchino\b", r"chinese", r"\bs-?chinese", r"japon", r"japanese", r"\bjp\b", r"coreano", r"korean",
                 r"gemstone"]


def is_asian_edition(title: str) -> bool:
    t = norm(title)
    return any(re.search(p, t) for p in ASIAN_EDITION)


PRIORITY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}


def is_pokemon_tcg(title: str) -> bool:
    t = norm(title)
    if "pokemon" not in t:
        return False
    if any(re.search(p, t) for p in NOT_TCG):
        return False
    return any(re.search(p, t) for p in TCG_MARKERS)


def category_of(title: str) -> tuple[str, str]:
    t = norm(title)
    for cat, prio, pats in CATEGORIES:
        if any(re.search(p, t) for p in pats):
            return cat, prio
    return "other", "P3"


def is_anniversary(title: str) -> bool:
    t = norm(title)
    return any(re.search(p, t) for p in ANNIVERSARY)


def priority_of(title: str, overrides: dict | None = None) -> str:
    cat, prio = category_of(title)
    if overrides and cat in overrides:
        prio = overrides[cat]
    if is_anniversary(title) and cat not in SMALL:   # aniversario sube a P0, salvo productos chicos
        prio = "P0"
    return prio


SERIES_NAMES = {"mega evolution", "mega evolucion", "megaevolucion", "scarlet & violet", "scarlet violet",
                "escarlata y purpura", "sword & shield"}


def short_expansion(exp: str) -> str:
    """'Mega Evolution—Delta Reign' -> 'delta reign' (la parte que identifica al set)."""
    return norm(re.split(r"[—–]", exp)[-1])


def expansion_of(title: str, expansions: list[str]) -> str | None:
    """Detecta la expansión en un título. Prefiere el nombre del set ('Delta Reign') sobre el de la
    serie ('Mega Evolution'), porque la serie aparece en muchos sets distintos."""
    t = f" {norm(title)} "
    hits = [e for e in expansions if short_expansion(e) and f" {short_expansion(e)} " in t]
    if not hits:
        return None
    specific = [e for e in hits if short_expansion(e) not in SERIES_NAMES]
    return max(specific or hits, key=lambda e: len(short_expansion(e)))


def match_key(title: str, expansions: list[str], gtin: str | None = None) -> str:
    """Llave para agrupar el MISMO producto entre tiendas.
    Solo agrupa con evidencia fuerte (GTIN, o expansión + categoría específica); si no, por título normalizado.
    Así se evita comparar productos distintos con nombres parecidos."""
    if gtin and re.fullmatch(r"\d{8,14}", gtin):
        return f"gtin:{gtin.zfill(14)}"
    exp = expansion_of(title, expansions)
    cat, _ = category_of(title)
    if exp and cat not in ("other", "collection_box"):
        return f"exp:{short_expansion(exp)}|cat:{cat}"
    words = [w for w in norm(title).split() if w not in {"pokemon", "tcg", "jcc", "de", "la", "el", "the", "y", "en"}]
    return "title:" + " ".join(words[:12])


# ------------------- vendedores -------------------
SELLER_GRADES = {
    "A": "Fabricante o tienda oficial verificada",
    "B": "Retailer oficial con venta directa",
    "C": "Marketplace con vendedor confiable",
    "D": "Vendedor no verificado",
    "E": "Publicación sospechosa",
}


def grade_seller(seller_type: str, reputation: dict | None, price: float | None,
                 peer_prices: list[float] | None = None) -> tuple[str, list[str]]:
    """Devuelve (grado, razones). No garantiza autenticidad: es una señal de riesgo."""
    reasons: list[str] = []
    rep = reputation or {}
    if price and peer_prices and len(peer_prices) >= 2:
        med = statistics.median(peer_prices)
        if med and price < 0.6 * med:
            reasons.append(f"precio {price:.0f} < 60% de la mediana {med:.0f}")
            return "E", reasons
    if seller_type == "official_store" and rep.get("brand_official"):
        return "A", ["tienda oficial de la marca"]
    if seller_type == "first_party":
        return "B", ["vendido directamente por la tienda"]
    if seller_type in ("official_store", "marketplace_seller"):
        level = (rep.get("power_seller_status") or "").lower()
        sales = rep.get("transactions_completed") or 0
        if seller_type == "official_store":
            reasons.append("tienda oficial del marketplace (no necesariamente de Pokémon)")
            return "C", reasons
        if level in ("platinum", "gold") and sales >= 100:
            return "C", [f"reputación {level}, {sales} ventas"]
        if sales < 10:
            return "E", [f"vendedor con {sales} ventas"]
        return "D", ["vendedor sin reputación alta"]
    return "D", ["vendedor desconocido"]
