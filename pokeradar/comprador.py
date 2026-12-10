"""🖥️ COMPRA ASISTIDA — corre en TU computadora, no en el servidor.

Qué hace:
  1. Abre una ventana de Google Chrome con un perfil propio de PokéRadar (la primera vez inicias sesión en
     Walmart, Liverpool y Gameplanet en esa ventana y dejas guardadas tu dirección y tu tarjeta).
  2. Se queda escuchando al carril rápido del servidor (por ntfy). Cuando uno de tus productos LOS QUIERO
     tiene stock: suena una alarma, abre el producto en esa ventana, presiona "Agregar al carrito" y te
     lleva al carrito / pantalla de pago.
  3. TÚ confirmas el pago. Este programa NUNCA presiona "Pagar", "Confirmar compra" ni "Realizar pedido",
     nunca escribe datos de tarjeta, no resuelve captchas y compra máximo 1 pieza.

Uso:
  python -m pokeradar comprador              # escuchar (déjalo abierto)
  python -m pokeradar comprador --login      # solo abrir la ventana para iniciar sesión en las tiendas
  python -m pokeradar comprador --probar URL # probar el flujo con cualquier producto (no paga nada)

Necesita: Google Chrome instalado, `pip install playwright httpx python-dotenv pyyaml` y NTFY_TOPIC en .env
(el mismo tema que usa el servidor)."""
from __future__ import annotations

import json
import os
import platform
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

PROFILE = Path.home() / ".pokeradar-chrome"
STORES = {
    "walmart.com.mx": {
        "name": "Walmart", "login": "https://www.walmart.com.mx/account/login",
        "add": r"agregar al carrito|^agregar$|añadir al carrito|add to cart",
        "cart": "https://www.walmart.com.mx/cart",
    },
    "liverpool.com.mx": {
        "name": "Liverpool", "login": "https://www.liverpool.com.mx/tienda/users/login",
        "add": r"agregar a mi bolsa|agregar a la bolsa|añadir a mi bolsa|agregar al carrito",
        "go": r"ver mi bolsa|ver bolsa|ir a mi bolsa|ir a la bolsa|comprar ahora",
        "cart": None,
    },
    "gameplanet.com": {
        "name": "Gameplanet", "login": "https://gameplanet.com/account",
        "add": r"agregar al carrito|añadir al carrito|apartar|reservar|comprar ahora",
        "cart": "https://gameplanet.com/cart",
    },
    "juguetron.mx": {
        "name": "Juguetron", "login": "https://www.juguetron.mx/login",
        "add": r"agregar al carrito|añadir al carrito|comprar",
        "cart": "https://www.juguetron.mx/checkout/#/cart",
    },
}
for _dom, _name in (("mexplay.com", "Mexplay"), ("colecciona.mx", "Colecciona"), ("kantocards.com", "Kanto Cards")):
    STORES[_dom] = {"name": _name, "login": f"https://{'www.' if _dom == 'mexplay.com' else ''}{_dom}/account/login",
                    "add": r"agregar al carrito|añadir al carrito|add to cart|comprar ahora",
                    "cart": f"https://{'www.' if _dom == 'mexplay.com' else ''}{_dom}/cart"}
NEVER_CLICK = re.compile(r"pagar|confirmar|realizar pedido|place order|finalizar|comprar y pagar|pay", re.I)


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def store_for(url: str) -> dict | None:
    host = (urlparse(url).hostname or "").lower()
    if urlparse(url).scheme != "https":
        return None
    for dom, cfg in STORES.items():
        if host == dom or host.endswith("." + dom):
            return cfg
    return None


def alarm(title: str, text: str) -> None:
    """Sonido + notificación de escritorio (Mac, Windows o Linux)."""
    system = platform.system()
    try:
        if system == "Darwin":
            safe = lambda s: s.replace('"', "'")
            subprocess.Popen(["osascript", "-e", f'display notification "{safe(text)}" with title "{safe(title)}" sound name "Glass"'])
            for _ in range(3):
                subprocess.Popen(["afplay", "/System/Library/Sounds/Sosumi.aiff"])
                time.sleep(0.4)
        elif system == "Windows":
            import winsound
            for _ in range(3):
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
                time.sleep(0.4)
        else:
            print("\a\a\a", flush=True)
    except Exception:
        print("\a", flush=True)


# --------------------------------------------------------------------------- navegador
class Browser:
    def __init__(self):
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        self.ctx = None

    def ensure(self):
        if self.ctx is not None:
            try:
                self.ctx.pages  # noqa: B018 — ¿sigue viva?
                return self.ctx
            except Exception:
                self.ctx = None
        PROFILE.mkdir(exist_ok=True)
        self.ctx = self.pw.chromium.launch_persistent_context(
            str(PROFILE), channel="chrome", headless=False, no_viewport=True,
            args=["--start-maximized"], locale="es-MX")
        return self.ctx

    def login_tabs(self):
        ctx = self.ensure()
        for cfg in STORES.values():
            p = ctx.new_page()
            try:
                p.goto(cfg["login"], wait_until="domcontentloaded", timeout=30000)
            except Exception:
                pass

    def _click(self, page, pattern: str, timeout_ms: int) -> bool:
        rx = re.compile(pattern, re.I)
        deadline = time.time() + timeout_ms / 1000
        while time.time() < deadline:
            for role in ("button", "link"):
                try:
                    loc = page.get_by_role(role, name=rx)
                    for i in range(min(loc.count(), 5)):
                        el = loc.nth(i)
                        name = (el.inner_text(timeout=500) or "").strip()
                        if NEVER_CLICK.search(name) and not re.search(r"agregar|añadir|apartar", name, re.I):
                            continue
                        if el.is_visible() and el.is_enabled():
                            el.scroll_into_view_if_needed(timeout=1000)
                            el.click(timeout=2000)
                            return True
                except Exception:
                    pass
            time.sleep(0.3)
        return False

    def buy(self, url: str) -> str:
        cfg = store_for(url)
        if not cfg:
            return "tienda no permitida"
        ctx = self.ensure()
        page = ctx.new_page()
        page.bring_to_front()
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        added = self._click(page, cfg["add"], 12000)
        if not added:
            return "abrí el producto; no encontré el botón de agregar (hazlo tú)"
        time.sleep(1.5)
        if cfg.get("go") and self._click(page, cfg["go"], 4000):
            return "agregado; te dejé en tu bolsa"
        if cfg.get("cart"):
            page.goto(cfg["cart"], wait_until="domcontentloaded", timeout=30000)
            return "agregado; te dejé en el carrito"
        return "agregado al carrito"


# --------------------------------------------------------------------------- escucha (ntfy)
def listen(topic: str, out: "queue.Queue[dict]") -> None:
    import httpx
    url = f"https://ntfy.sh/{topic}-compra/json"
    while True:
        try:
            with httpx.stream("GET", url, params={"since": "2m"}, timeout=httpx.Timeout(10, read=90)) as r:
                for line in r.iter_lines():
                    if not line:
                        continue
                    ev = json.loads(line)
                    if ev.get("event") != "message":
                        continue
                    try:
                        msg = json.loads(ev.get("message") or "{}")
                    except json.JSONDecodeError:
                        continue
                    if time.time() - float(msg.get("ts", 0)) > 180:
                        continue          # aviso viejo: ya no sirve
                    out.put(msg)
        except Exception as exc:
            log(f"(reconectando con el servidor: {type(exc).__name__})")
            time.sleep(3)


def main(argv: list[str]) -> int:
    try:
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    except Exception:
        pass
    try:
        import playwright  # noqa: F401
    except ImportError:
        print("Falta Playwright. Instálalo con:  pip install playwright")
        return 1
    b = Browser()
    if "--login" in argv:
        b.login_tabs()
        input("Inicia sesión en las tiendas en la ventana de Chrome y presiona Enter aquí para cerrar… ")
        return 0
    if "--probar" in argv:
        url = argv[argv.index("--probar") + 1]
        alarm("PokéRadar (prueba)", "Abriendo producto de prueba")
        log("Prueba: " + b.buy(url))
        input("Revisa la ventana de Chrome. Enter para cerrar… ")
        return 0
    topic = (os.getenv("NTFY_TOPIC") or "").strip()
    if not topic:
        print("Falta NTFY_TOPIC en el archivo .env (el mismo que tiene el servidor).")
        return 1
    b.ensure()
    q: "queue.Queue[dict]" = queue.Queue()
    threading.Thread(target=listen, args=(topic, q), daemon=True).start()
    log("🖥️ Compra asistida lista. Deja esta ventana y Chrome abiertos. (Ctrl+C para salir)")
    recent: dict[str, float] = {}
    while True:
        try:
            msg = q.get(timeout=1)
        except queue.Empty:
            continue
        url = str(msg.get("url") or "")
        if not store_for(url):
            log(f"Ignorado (tienda no permitida): {url}")
            continue
        if time.time() - recent.get(url, 0) < 600:
            continue
        recent[url] = time.time()
        name = msg.get("name") or "Producto"
        alarm("🚨 LOS QUIERO — HAY STOCK", f"{name} en {store_for(url)['name']}")
        log(f"🚨 {name} → {url}")
        try:
            log("   " + b.buy(url) + ". Confirma el pago tú.")
        except Exception as exc:
            log(f"   No pude completar la compra asistida ({type(exc).__name__}); abre el link de Telegram.")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
