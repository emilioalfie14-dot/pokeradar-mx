"""Motor de descubrimiento: comunicados oficiales de The Pokémon Company (press.pokemon.com).

No hay RSS oficial; se lee la portada del centro de prensa (respetando Crawl-Delay: 5 de robots.txt),
se filtran comunicados del JCC/TCG y se abre cada comunicado NUEVO una sola vez para extraer
expansión, fecha de lanzamiento y productos anunciados."""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..classify import norm
from ..models import Announcement, MonitorResult
from .base import Monitor

TCG_WORDS = [r"trading card game", r"\btcg\b", r"\bjcc\b", r"juego de cartas", r"expansi[oó]n", r"expansion",
             r"elite trainer", r"booster", r"entrenador [eé]lite", r"colecci[oó]n", r"collection"]

SERIES = r"(Scarlet\s*&\s*Violet|Escarlata\s+y\s+P[uú]rpura|Mega\s+Evolution|Megaevoluci[oó]n|Mega\s+Evoluci[oó]n)"
EXPANSION_RE = re.compile(SERIES + r"\s*[—–-]\s*([A-ZÁÉÍÓÚ][\w'’]+(?:\s+[A-ZÁÉÍÓÚ][\w'’]+){0,3})")

PRODUCT_TYPES = {
    "Elite Trainer Box": [r"elite trainer box", r"caja de entrenador [eé]lite"],
    "Pokémon Center Elite Trainer Box": [r"pok[eé]mon center elite trainer box"],
    "Booster Bundle": [r"booster bundle"],
    "Booster Display Box": [r"booster display", r"booster box", r"caja de sobres"],
    "Booster Pack": [r"booster pack", r"sobres? de mejora"],
    "Ultra-Premium Collection": [r"ultra[- ]premium collection"],
    "Premium Collection": [r"(?<!ultra-)(?<!ultra )premium collection"],
    "Collection Box": [r"\bcollection box\b"],
    "Build & Battle": [r"build (&|and) battle"],
    "Tin": [r"\btins?\b"],
    "Three-Booster Blister": [r"(three|3)[- ]booster blister", r"blister"],
}

MONTHS = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
          "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
          "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7, "august": 8,
          "september": 9, "october": 10, "november": 11, "december": 12}
DATE_ES = re.compile(r"(\d{1,2}) de (" + "|".join(MONTHS) + r")(?: de|,)? (\d{4})", re.I)
DATE_EN = re.compile(r"(" + "|".join(MONTHS) + r") (\d{1,2}),? (\d{4})", re.I)
RELEASE_HINT = re.compile(r"(lanz|disponible|llega|a la venta|available|launch|release|arriv)", re.I)


STRONG_TCG = [r"trading card game", r"\btcg\b", r"\bjcc\b", r"juego de cartas", r"elite trainer", r"booster",
              r"entrenador [eé]lite"]
NOT_TCG_NEWS = [r"pokopia", r"videojuego", r"video game", r"nintendo switch", r"pok[eé]mon go\b", r"\bunite\b",
                r"legends", r"leyendas", r"pase de expansi[oó]n", r"expansion pass", r"pocket"]


def is_tcg(text: str) -> bool:
    """Solo comunicados del juego de cartas físico (no videojuegos ni TCG Pocket)."""
    t = text.lower()
    return any(re.search(p, t) for p in STRONG_TCG) and not any(re.search(p, t) for p in NOT_TCG_NEWS)


def find_dates(text: str) -> list[tuple[int, str]]:
    out = []
    for m in DATE_ES.finditer(text):
        d, mo, y = int(m.group(1)), MONTHS[m.group(2).lower()], int(m.group(3))
        out.append((m.start(), f"{y:04d}-{mo:02d}-{d:02d}"))
    for m in DATE_EN.finditer(text):
        mo, d, y = MONTHS[m.group(1).lower()], int(m.group(2)), int(m.group(3))
        out.append((m.start(), f"{y:04d}-{mo:02d}-{d:02d}"))
    return sorted(out)


def release_date_from(text: str) -> str | None:
    """Primera fecha que aparece cerca de una palabra de lanzamiento."""
    for pos, iso in find_dates(text):
        window = text[max(0, pos - 160): pos + 40]
        if RELEASE_HINT.search(window):
            return iso
    return None


def expansion_from(text: str) -> str | None:
    m = EXPANSION_RE.search(text)
    if not m:
        return None
    series = re.sub(r"\s+", " ", m.group(1))
    name = m.group(2).strip()
    name = re.sub(r"\s+(Expansion|Expansi[oó]n|Brings|Llega|Arrives|Is|Now)$", "", name)
    return f"{series}—{name}"


def products_from(text: str, expansion: str | None) -> list[str]:
    t = text.lower()
    found = [ptype for ptype, pats in PRODUCT_TYPES.items() if any(re.search(p, t) for p in pats)]
    if "Pokémon Center Elite Trainer Box" in found and "Elite Trainer Box" in found:
        pass  # ambos son productos distintos
    prefix = (expansion.split("—")[-1] + " ") if expansion else ""
    return [f"Pokémon TCG {prefix}{p}".strip() for p in found]


class PokemonNewsMonitor(Monitor):
    method = "pokemon_news"

    def run(self) -> MonitorResult:
        res = MonitorResult()
        known = self.ctx.known_announcement_urls()
        for page in self.cfg.get("pages", []):
            r = self.client.get(page)
            r.raise_for_status()
            for title, url, date in self.parse_index(r.text, page):
                if url in known or not is_tcg(title):
                    continue
                ann = Announcement(title=title, official_url=url, announcement_date=date)
                try:
                    body = self.client.get(url)
                    if body.status_code == 200:
                        self.enrich(ann, body.text)
                except Exception as exc:  # el índice ya es útil aunque falle el detalle
                    self.ctx.log(f"[pokemon_news] detalle falló {url}: {exc}")
                ann.expansion = ann.expansion or expansion_from(title)
                res.announcements.append(ann)
                known.add(url)
        return res

    @staticmethod
    def parse_index(html: str, base: str) -> list[tuple[str, str, str | None]]:
        soup = BeautifulSoup(html, "html.parser")
        out, seen = [], set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "/releases/" not in href:
                continue
            url = urljoin(base, href).split("#")[0]
            title = " ".join(a.get_text(" ").split())
            if not title or url in seen:
                continue
            seen.add(url)
            date = None
            container = a.find_parent(["article", "li", "div"])
            if container:
                m = re.search(r"(\d{4}-\d{2}-\d{2})|(\d{2})/(\d{2})/(\d{4})", container.get_text(" "))
                if m:
                    date = m.group(1) or f"{m.group(4)}-{m.group(3)}-{m.group(2)}"   # dd/mm/yyyy
            out.append((title, url, date))
        return out

    @staticmethod
    def enrich(ann: Announcement, html: str) -> None:
        soup = BeautifulSoup(html, "html.parser")
        for s in soup(["script", "style", "nav", "footer"]):
            s.decompose()
        text = " ".join(soup.get_text(" ").split())
        h1 = soup.find("h1")
        if h1 and h1.get_text(strip=True):
            ann.title = " ".join(h1.get_text(" ").split())
        ann.expansion = expansion_from(ann.title) or expansion_from(text)
        ann.release_date = release_date_from(text)
        ann.products = products_from(text, ann.expansion)
