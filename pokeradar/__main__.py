"""CLI de PokéRadar MX.

  python -m pokeradar run            # radar continuo (monitores + alertas + reportes)
  python -m pokeradar tick           # una pasada respetando la frecuencia de cada tienda (para cron/GitHub Actions)
  python -m pokeradar site [carpeta]  # genera la página de estado (index.html)
  python -m pokeradar once           # una sola pasada de todas las tiendas habilitadas
  python -m pokeradar once juguetibici pokemon_news
  python -m pokeradar fastlane       # 🎯 carril rápido 24/7 para los productos de config/wanted.yaml
  python -m pokeradar fastlane-once  # una pasada del carril rápido (prueba): dónde está cada producto y su estado
  python -m pokeradar comprador      # 🖥️ compra asistida en TU computadora (abre tu Chrome al haber stock)
  python -m pokeradar web            # dashboard en http://localhost:8000
  python -m pokeradar watch URL      # vigilar una URL de producto (tienda detectada por dominio)
  python -m pokeradar target "texto del producto" 900   # precio objetivo
  python -m pokeradar test-alert     # manda una alerta de prueba a Telegram/correo
  python -m pokeradar report         # imprime el reporte diario
  python -m pokeradar ml-auth        # autoriza la API de Mercado Libre (una vez)
  python -m pokeradar ml-store URL   # fija la tienda oficial de Pokémon a partir de una publicación suya
"""
from __future__ import annotations

import sys

from . import alerts
from .db import now_iso
from .http import domain_allowed
from .scheduler import Radar
from .settings import load_settings


def store_for_url(settings, url: str) -> str | None:
    from urllib.parse import urlparse
    host = urlparse(url).hostname or ""
    for code, cfg in settings.stores.items():
        d = cfg["official_domain"]
        if host == d or host.endswith("." + d):
            return code
    return None


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    cmd, args = argv[0], argv[1:]
    s = load_settings()

    if cmd == "web":
        import uvicorn
        uvicorn.run("pokeradar.web.app:app", host="0.0.0.0", port=int(args[0]) if args else 8000)
        return 0

    if cmd in ("fastlane", "fastlane-once"):
        from .fastlane import FastLane
        fl = FastLane(s)
        if cmd == "fastlane":
            fl.run_forever()
        else:
            for r in fl.once():
                print(r)
        return 0
    if cmd == "comprador":
        from .comprador import main as comprador_main
        return comprador_main(args)

    radar = Radar(s)
    if cmd == "run":
        radar.run_forever()
    elif cmd == "tick":
        radar.tick()
    elif cmd == "site":
        from pathlib import Path
        from .present import render_site
        out = Path(args[0] if args else "site")
        out.mkdir(parents=True, exist_ok=True)
        (out / "index.html").write_text(render_site(radar.conn, s), encoding="utf-8")
        print(f"✓ Página generada en {out / 'index.html'}")
    elif cmd == "once":
        codes = args or [c for c, cfg in s.stores.items() if cfg.get("enabled")]
        for c in codes:
            try:
                radar.run_store(c, result=radar._fetch(c))
            except Exception as exc:
                radar.run_store(c, error=exc)
        alerts.dispatch_pending(radar.conn, s)
    elif cmd == "watch":
        url = args[0]
        if not domain_allowed(url, s.allowed_domains):
            print("✗ Dominio fuera de la lista blanca. Solo se aceptan sitios oficiales.")
            return 1
        code = store_for_url(s, url)
        if not code:
            print("✗ No reconozco la tienda de esa URL.")
            return 1
        sid = radar.conn.execute("SELECT id FROM stores WHERE code=?", (code,)).fetchone()["id"]
        radar.conn.execute("INSERT OR IGNORE INTO watch_urls(store_id,url,origin,created_at) VALUES(?,?,?,?)",
                           (sid, url, "manual", now_iso()))
        print(f"✓ Vigilando en {s.stores[code]['name']}: {url}")
    elif cmd == "target":
        text, price = args[0], float(args[1])
        n = radar.conn.execute("UPDATE products SET target_price=? WHERE name LIKE ?", (price, f"%{text}%")).rowcount
        print(f"✓ Precio objetivo ${price:,.0f} aplicado a {n} producto(s).")
    elif cmd == "test-alert":
        radar.engine._alert("TEST", message="POKÉRADAR MX — PRUEBA\n\nSi lees esto, las alertas funcionan. ✅",
                            url="https://press.pokemon.com/es-MX/", dedupe=f"TEST:{now_iso()}")
        n = alerts.dispatch_pending(radar.conn, s)
        print(f"Canales: {alerts.channels(s) or ['consola']}; enviadas: {n}")
    elif cmd == "report":
        print(alerts.build_report(radar.conn, int(args[0]) if args else 24))
    elif cmd == "ml-auth":
        from .monitors.mercadolibre import TOKEN_KEY, authorize_url, exchange_code
        if not (s.ml_client_id and s.ml_client_secret and s.ml_redirect_uri):
            print("Configura ML_CLIENT_ID, ML_CLIENT_SECRET y ML_REDIRECT_URI en .env (ver README).")
            return 1
        print("1) Abre esta URL, inicia sesión y autoriza:\n  ", authorize_url(s.ml_client_id, s.ml_redirect_uri))
        code = input("2) Pega aquí el valor de ?code= de la URL a la que te redirigió: ").strip()
        tok = exchange_code(radar.client, s, code)
        radar.ctx.kv_set(TOKEN_KEY, tok)
        print("✓ Mercado Libre autorizado. Pon enabled: true en config/sources.yaml (mercadolibre).\n"
              f"  Para GitHub Actions guarda este secreto ML_REFRESH_TOKEN = {tok.get('refresh_token')}")
    elif cmd == "ml-store":
        from .monitors.mercadolibre import API, MercadoLibreMonitor, item_id_from_url
        iid = item_id_from_url(args[0]) if args else None
        if not iid:
            print("Pega la URL de una publicación (contiene MLM-123456789) vendida por la tienda oficial de Pokémon.")
            return 1
        mon = MercadoLibreMonitor("mercadolibre", s.stores["mercadolibre"], radar.client, radar.ctx)
        it = mon._get(f"/items/{iid}")
        osid = it.get("official_store_id")
        if not osid:
            print(f"✗ '{it.get('title')}' NO es de una tienda oficial (es un vendedor normal). Busca una publicación "
                  "que diga 'Tienda oficial Pokémon'.")
            return 1
        ids = set(radar.ctx.kv_get("ml_official_store_ids", [])) | {osid}
        radar.ctx.kv_set("ml_official_store_ids", sorted(ids))
        seller = mon._seller(it.get("seller_id"))
        print(f"✓ Tienda oficial fijada: official_store_id={osid} (vendedor {seller.get('nickname')}).\n"
              f"  Verifica que sea de Pokémon y no 'Tienda oficial de Mercado Libre' u otra marca.\n"
              f"  Si usas GitHub Actions, agrega {osid} en official_store_ids de config/sources.yaml.")
    else:
        print(f"Comando desconocido: {cmd}\n{__doc__}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
