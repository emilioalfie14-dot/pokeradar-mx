"""Orquestador: corre cada monitor según su frecuencia, procesa cambios y despacha alertas."""
from __future__ import annotations

import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo

from . import alerts
from .db import connect, kv_get, kv_set, now_iso, store_id, sync_stores
from .engine import Engine
from .http import SafeClient, SourceBlocked
from .monitors import REGISTRY

MX = ZoneInfo("America/Mexico_City")


def _locked(fn):
    def wrapper(self, *a, **k):
        with self.lock:
            return fn(self, *a, **k)
    return wrapper


class Context:
    """Lo que un monitor puede consultar del sistema (sin tocar la BD directamente)."""

    def __init__(self, conn, settings, engine: Engine, log=print):
        self.conn, self.settings, self.engine, self.log = conn, settings, engine, log
        self.lock = threading.RLock()   # los monitores corren en hilos; la BD se toca con candado

    @_locked
    def keywords(self) -> list[str]:
        kws = list(self.settings.raw.get("search_keywords", []))
        rows = self.conn.execute(
            "SELECT DISTINCT expansion FROM official_announcements WHERE expansion IS NOT NULL "
            "AND (release_date IS NULL OR release_date >= date('now','-120 days'))").fetchall()
        for r in rows:
            kws.append("pokemon " + r["expansion"].split("—")[-1])
        return list(dict.fromkeys(kws))

    @_locked
    def watch_urls(self, code: str) -> list[str]:
        return [r["url"] for r in self.conn.execute(
            "SELECT w.url FROM watch_urls w JOIN stores s ON s.id=w.store_id WHERE s.code=? ORDER BY w.id", (code,))]

    @_locked
    def unwatch(self, url: str) -> None:
        self.conn.execute("DELETE FROM watch_urls WHERE url=? AND origin='sitemap'", (url,))

    @_locked
    def known_announcement_urls(self) -> set[str]:
        return {r["official_url"] for r in self.conn.execute("SELECT official_url FROM official_announcements")}

    @_locked
    def kv_get(self, k, d=None):
        return kv_get(self.conn, k, d)

    @_locked
    def kv_set(self, k, v):
        kv_set(self.conn, k, v)


class Radar:
    def __init__(self, settings, log=print, transport=None):
        self.s = settings
        self.log = log
        self.conn = connect(settings.db_path)
        sync_stores(self.conn, settings.stores)
        self.engine = Engine(self.conn, settings)
        self._reclassify()
        self.ctx = Context(self.conn, settings, self.engine, log)
        self.client = SafeClient(settings.user_agent, settings.allowed_domains, transport=transport)
        for cfg in settings.stores.values():
            if cfg.get("min_interval_seconds") and cfg.get("official_domain"):
                self.client.host_interval[cfg["official_domain"].removeprefix("www.")] = float(cfg["min_interval_seconds"])
        self.backoff: dict[str, float] = {}

    def _reclassify(self) -> None:
        """Aplica las reglas de categoría/prioridad vigentes a productos ya guardados."""
        from . import classify
        from .monitors.pokemon_news import is_tcg
        for r in self.conn.execute("SELECT id, title FROM official_announcements").fetchall():
            if not is_tcg(r["title"]):
                self.conn.execute("DELETE FROM official_announcements WHERE id=?", (r["id"],))
                self.conn.execute("DELETE FROM alerts WHERE alert_type='OFFICIAL_ANNOUNCEMENT' AND message LIKE ?",
                                  (f"%{r['title'][:40]}%",))
        # Mercado Libre no permite confirmar existencias: nada de ahí se da por "disponible".
        self.conn.execute("UPDATE listings SET availability='unknown' WHERE availability IN ('available','preorder') "
                          "AND store_id IN (SELECT id FROM stores WHERE method='mercadolibre_store')")
        for r in self.conn.execute("SELECT id, name FROM products").fetchall():
            cat, _ = classify.category_of(r["name"])
            self.conn.execute("UPDATE products SET category=?, priority=? WHERE id=?",
                              (cat, classify.priority_of(r["name"]), r["id"]))

    def due_stores(self) -> list[str]:
        out = []
        for code, cfg in self.s.stores.items():
            if not cfg.get("enabled") or cfg.get("method") not in REGISTRY:
                continue
            if time.time() < self.backoff.get(code, 0):
                continue
            if cfg.get("method") == "mercadolibre_api" and not self._ml_ready():
                continue      # se activa solo en cuanto autorices Mercado Libre
            row = self.conn.execute("SELECT last_run_at FROM stores WHERE code=?", (code,)).fetchone()
            last = datetime.fromisoformat(row["last_run_at"]).timestamp() if row and row["last_run_at"] else 0
            if time.time() - last >= int(cfg.get("interval_seconds", 600)):
                out.append(code)
        return out

    def _fetch(self, code: str):
        cfg = dict(self.s.stores[code])
        mon = REGISTRY[cfg["method"]](code, cfg, self.client, self.ctx)
        result = mon.run()
        # Solo venta directa de la tienda (o tienda oficial de la marca): fuera revendedores.
        if not cfg.get("reseller") and cfg.get("only_first_party", self.s.raw.get("only_first_party", True)):
            keep = {"first_party", "official_store"}
            before = len(result.observations)
            result.observations = [o for o in result.observations if o.seller_type in keep]
            if before != len(result.observations):
                self.log(f"[{code}] descartados por ser de revendedores: {before - len(result.observations)}")
        return result

    def run_store(self, code: str, result=None, error: Exception | None = None) -> list[str]:
        sid = store_id(self.conn, code)
        if error is not None:
            status = "blocked" if isinstance(error, SourceBlocked) else "error"
            fails = self.ctx.kv_get(f"fails:{code}", 0) + 1
            self.ctx.kv_set(f"fails:{code}", fails)
            wait = min(3600 * 6, 60 * 2 ** fails) if status == "blocked" else min(1800, 30 * 2 ** fails)
            self.backoff[code] = time.time() + wait
            self.conn.execute("UPDATE stores SET monitoring_status=?, last_run_at=?, last_error=? WHERE id=?",
                              (status, now_iso(), f"{type(error).__name__}: {error}"[:500], sid))
            self.log(f"[{code}] {status}: {error} (reintento en {wait // 60} min)")
            return []
        self.ctx.kv_set(f"fails:{code}", 0)
        events = self.engine.process(code, result)
        self.log(f"[{code}] ok: {len(result.observations)} listados, {len(result.announcements)} anuncios, "
                 f"eventos={events or 'ninguno'}")
        return events

    def _ml_setup(self) -> None:
        """Autorización de Mercado Libre desde GitHub (inputs del workflow), sin necesidad de computadora."""
        import os
        from .monitors.mercadolibre import TOKEN_KEY, MercadoLibreMonitor, exchange_code, item_id_from_url
        code = (os.getenv("ML_AUTH_CODE") or "").strip()
        if code:
            try:
                self.ctx.kv_set(TOKEN_KEY, exchange_code(self.client, self.s, code))
                self.log("[mercadolibre] ✓ autorizado")
            except Exception as exc:
                self.log(f"[mercadolibre] ✗ no se pudo autorizar (el código dura ~10 min y sirve una vez): {exc}")
        url = (os.getenv("ML_STORE_URL") or "").strip()
        if url and item_id_from_url(url) and "mercadolibre" in self.s.stores:
            mon = MercadoLibreMonitor("mercadolibre", self.s.stores["mercadolibre"], self.client, self.ctx)
            try:
                it = mon._get(f"/items/{item_id_from_url(url)}")
                if it.get("official_store_id"):
                    ids = set(self.ctx.kv_get("ml_official_store_ids", [])) | {it["official_store_id"]}
                    self.ctx.kv_set("ml_official_store_ids", sorted(ids))
                    self.log(f"[mercadolibre] ✓ tienda oficial fijada: {it['official_store_id']} ({it.get('title')})")
                else:
                    self.log(f"[mercadolibre] ✗ esa publicación NO es de tienda oficial: {it.get('title')}")
            except Exception as exc:
                self.log(f"[mercadolibre] ✗ no pude leer la publicación: {exc}")

    def _ml_ready(self) -> bool:
        import os
        return bool(self.ctx.kv_get("ml_token") or os.getenv("ML_REFRESH_TOKEN"))

    def tick(self) -> None:
        self._ml_setup()
        codes = self.due_stores()
        if codes:
            # La descarga va en paralelo (una tienda no frena a otra); la escritura en BD es secuencial.
            with ThreadPoolExecutor(max_workers=min(6, len(codes))) as pool:
                futures = {c: pool.submit(self._fetch, c) for c in codes}
            for code, fut in futures.items():
                try:
                    self.run_store(code, result=fut.result())
                except Exception as exc:
                    if not isinstance(exc, SourceBlocked):
                        self.log(traceback.format_exc(limit=2))
                    self.run_store(code, error=exc)
        alerts.dispatch_pending(self.conn, self.s, self.log)
        self._hello()
        self._special_demo()
        self._reports()

    def _hello(self) -> None:
        """Al encender (y tras cada rediseño) manda un resumen: qué hay disponible y dónde."""
        if self.ctx.kv_get("summary_v2_sent") or not alerts.channels(self.s):
            return
        skip = "" if self._ml_ready() else " AND method!='mercadolibre_api'"
        if self.conn.execute(f"SELECT 1 FROM stores WHERE monitoring_status='pending'{skip}").fetchone():
            return
        self._send_summary("SUMMARY:hello")
        if self.conn.execute("SELECT status FROM alerts WHERE dedupe_key='SUMMARY:hello'").fetchone()[0] == "sent":
            self.ctx.kv_set("summary_v2_sent", True)
        else:
            self.conn.execute("DELETE FROM alerts WHERE dedupe_key='SUMMARY:hello'")

    def _special_demo(self) -> None:
        """Una sola vez: muestra cómo se ve una alerta especial, con un producto real disponible."""
        if self.ctx.kv_get("special_demo_sent") or not self.s.telegram_token:
            return
        r = self.conn.execute("""SELECT l.*, p.category, p.priority, s.name store FROM listings l
            JOIN products p ON p.id=l.product_id JOIN stores s ON s.id=l.store_id
            WHERE l.availability='available' AND l.seller_type='first_party' AND p.category='elite_trainer_box'
            ORDER BY CASE s.code WHEN 'liverpool' THEN 0 WHEN 'walmart' THEN 1 ELSE 2 END, l.price LIMIT 1""").fetchone()
        if not r:
            return
        from .present import alert_html
        body = alert_html("RESTOCK", title=r["title"], store=r["store"].split(" —")[0], price=r["price"],
                          category=r["category"], priority=r["priority"], seller=None, direct=True)
        body = "🧪 <b>PRUEBA: así se verá una alerta especial</b> (este producto ya estaba disponible)\n\n" + body
        try:
            alerts.send_telegram(self.s, body, r["url"], level="special", alert_type="RESTOCK", image_url=r["image_url"])
            self.ctx.kv_set("special_demo_sent", True)
        except Exception as exc:
            self.log(f"[alerts] demo especial falló: {exc}")

    def _send_summary(self, key: str) -> None:
        from .present import summary_html
        self.conn.execute("INSERT INTO alerts(alert_type,priority,message,url,dedupe_key,timestamp) VALUES(?,?,?,?,?,?)",
                          ("SUMMARY", "P0", summary_html(self.conn, self.s.site_url), self.s.site_url, key, now_iso()))
        alerts.dispatch_pending(self.conn, self.s, self.log)

    def _reports(self) -> None:
        now = datetime.now(MX)
        hour = int(self.s.raw.get("report_hour", 9))
        if now.hour == hour:
            if self.ctx.kv_get("report_daily") != now.date().isoformat():
                self._send_summary(f"SUMMARY:{now.date().isoformat()}")
                self.ctx.kv_set("report_daily", now.date().isoformat())
            if now.weekday() == 0 and self.ctx.kv_get("report_weekly") != now.date().isoformat():
                self._send_report(24 * 7)
                self.ctx.kv_set("report_weekly", now.date().isoformat())

    def _send_report(self, hours: int) -> None:
        text = alerts.build_report(self.conn, hours)
        self.conn.execute("INSERT INTO alerts(alert_type,priority,message,dedupe_key,timestamp) VALUES(?,?,?,?,?)",
                          ("REPORT", "P3", text, f"REPORT:{hours}:{now_iso()}", now_iso()))
        alerts.dispatch_pending(self.conn, self.s, self.log)

    def run_forever(self, sleep_seconds: int = 20) -> None:
        self.log("PokéRadar MX corriendo. Ctrl+C para detener.")
        while True:
            try:
                self.tick()
            except Exception:
                self.log(traceback.format_exc())
            time.sleep(sleep_seconds)
