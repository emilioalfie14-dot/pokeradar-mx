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
        self.ctx = Context(self.conn, settings, self.engine, log)
        self.client = SafeClient(settings.user_agent, settings.allowed_domains, transport=transport)
        self.backoff: dict[str, float] = {}

    def due_stores(self) -> list[str]:
        out = []
        for code, cfg in self.s.stores.items():
            if not cfg.get("enabled") or cfg.get("method") not in REGISTRY:
                continue
            if time.time() < self.backoff.get(code, 0):
                continue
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
        if cfg.get("only_first_party", self.s.raw.get("only_first_party", True)):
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

    def tick(self) -> None:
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
        self._reports()

    def _hello(self) -> None:
        """Un solo mensaje al encender el radar: confirma que Telegram funciona y qué tiendas responden."""
        if self.ctx.kv_get("hello_sent") or not alerts.channels(self.s):
            return
        rows = self.conn.execute("SELECT s.name, s.monitoring_status, (SELECT COUNT(*) FROM listings l "
                                 "WHERE l.store_id=s.id) n FROM stores s WHERE s.monitoring_status!='disabled' "
                                 "ORDER BY s.name").fetchall()
        if not rows or any(r["monitoring_status"] == "pending" for r in rows):
            return
        icon = {"ok": "✅", "error": "⚠️", "blocked": "⛔"}
        lines = ["POKÉRADAR MX — ENCENDIDO ✅", "", "Ya estoy vigilando. Primera revisión:"]
        lines += [f"{icon.get(r['monitoring_status'], '•')} {r['name']}: {r['n']} productos" for r in rows]
        lines += ["", "Desde ahora te aviso de restocks, preventas, productos nuevos y bajas de precio."]
        self.conn.execute("INSERT INTO alerts(alert_type,priority,message,dedupe_key,timestamp) VALUES(?,?,?,?,?)",
                          ("HELLO", "P3", "\n".join(lines), "HELLO", now_iso()))
        alerts.dispatch_pending(self.conn, self.s, self.log)
        if self.conn.execute("SELECT status FROM alerts WHERE dedupe_key='HELLO'").fetchone()[0] == "sent":
            self.ctx.kv_set("hello_sent", True)
        else:
            self.conn.execute("DELETE FROM alerts WHERE dedupe_key='HELLO'")   # se reintenta en la próxima vuelta

    def _reports(self) -> None:
        now = datetime.now(MX)
        hour = int(self.s.raw.get("report_hour", 9))
        if now.hour == hour:
            if self.ctx.kv_get("report_daily") != now.date().isoformat():
                self._send_report(24)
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
