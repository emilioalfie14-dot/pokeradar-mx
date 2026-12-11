"""Cliente HTTP seguro y respetuoso.

- Solo permite dominios de la lista blanca (y exige HTTPS).
- Lee y respeta robots.txt (incluye Crawl-Delay).
- Limita la frecuencia por dominio.
- Si detecta CAPTCHA, 403 o 429, NO intenta evadirlo: marca la fuente como bloqueada y hace backoff.
"""
from __future__ import annotations

import threading
import time
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx


class DomainNotAllowed(Exception):
    pass


class RobotsDisallowed(Exception):
    pass


class SourceBlocked(Exception):
    """La fuente respondió con bloqueo/antibot. No se reintenta hasta el backoff."""


BLOCK_MARKERS = ("captcha", "are you a robot", "access denied", "px-captcha", "cf-chl", "verify you are human")


def domain_allowed(url: str, allowed: list[str]) -> bool:
    p = urlparse(url)
    if p.scheme != "https" or not p.hostname:
        return False
    host = p.hostname.lower()
    return any(host == d or host.endswith("." + d) for d in allowed)


class SafeClient:
    def __init__(self, user_agent: str, allowed_domains: list[str], min_interval: float = 2.0,
                 timeout: float = 20.0, transport: httpx.BaseTransport | None = None):
        self.allowed = allowed_domains
        self.min_interval = min_interval
        self.ua = user_agent
        self._client = httpx.Client(
            headers={"User-Agent": user_agent, "Accept-Language": "es-MX,es;q=0.9"},
            timeout=timeout, follow_redirects=False, transport=transport,
        )
        self._robots: dict[str, RobotFileParser | None] = {}
        self._last: dict[str, float] = {}
        self.host_interval: dict[str, float] = {}   # pausa propia por dominio (ej. gameplanet.com)
        self._lock = threading.Lock()

    # ---------- robots ----------
    def _robots_for(self, url: str) -> RobotFileParser | None:
        p = urlparse(url)
        base = f"{p.scheme}://{p.hostname}"
        if base not in self._robots:
            rp = RobotFileParser()
            try:
                r = self._client.get(base + "/robots.txt")
                if r.status_code == 200:
                    rp.parse(r.text.splitlines())
                    self._robots[base] = rp
                elif r.status_code in (401, 403):
                    rp.disallow_all = True       # convención: robots inaccesible por auth = no rastrear
                    self._robots[base] = rp
                else:
                    self._robots[base] = None     # sin robots.txt = sin restricciones declaradas
            except httpx.HTTPError:
                self._robots[base] = None
        return self._robots[base]

    def allowed_by_robots(self, url: str) -> bool:
        rp = self._robots_for(url)
        return True if rp is None else rp.can_fetch(self.ua, url)

    # ---------- rate limit ----------
    def _wait_turn(self, url: str) -> None:
        host = urlparse(url).hostname
        rp = self._robots_for(url)
        base = (host or "").removeprefix("www.")
        delay = self.host_interval.get(base, self.min_interval)
        if rp is not None:
            cd = rp.crawl_delay(self.ua) or rp.crawl_delay("*")
            if cd:
                delay = max(delay, float(cd))      # el crawl-delay de robots.txt siempre se respeta
        # Se reserva el turno con el candado y se duerme FUERA de él: así una tienda lenta no frena a las demás.
        with self._lock:
            now = time.monotonic()
            slot = max(now, self._last.get(host, 0) + delay)
            self._last[host] = slot
        if slot > now:
            time.sleep(slot - now)

    # ---------- request ----------
    def get(self, url: str, *, check_robots: bool = True, headers: dict | None = None,
            params: dict | None = None, max_redirects: int = 3) -> httpx.Response:
        for _ in range(max_redirects + 1):
            if not domain_allowed(url, self.allowed):
                raise DomainNotAllowed(url)
            if check_robots and not self.allowed_by_robots(url):
                raise RobotsDisallowed(url)
            self._wait_turn(url)
            r = self._client.get(url, headers=headers, params=params)
            if r.is_redirect and "location" in r.headers:
                url = str(r.next_request.url) if r.next_request else r.headers["location"]
                params = None
                continue
            self._raise_if_blocked(r)
            return r
        raise httpx.TooManyRedirects(url)

    def post(self, url: str, data: dict) -> httpx.Response:
        if not domain_allowed(url, self.allowed):
            raise DomainNotAllowed(url)
        self._wait_turn(url)
        r = self._client.post(url, data=data, headers={"Accept": "application/json"})
        return r

    @staticmethod
    def _raise_if_blocked(r: httpx.Response) -> None:
        if r.status_code in (403, 429):
            raise SourceBlocked(f"HTTP {r.status_code} en {r.request.url}")
        ctype = r.headers.get("content-type", "")
        if "html" in ctype and r.status_code == 200:
            head = r.text[:5000].lower()
            if any(m in head for m in BLOCK_MARKERS) and "<script type=\"application/ld+json\"" not in head:
                raise SourceBlocked(f"Página de verificación/antibot en {r.request.url}")

    def close(self):
        self._client.close()
