"""Motor de detección: compara cada observación contra el estado guardado y decide qué alertar.

Eventos detectados:
  NEW_LISTING     producto nuevo publicado (disponible o no)
  RESTOCK         agotado/próximamente/retirado -> disponible
  PREORDER        aparece o pasa a preventa
  PREORDER_TO_AVAILABLE
  PRICE_DROP      baja >= umbral
  TARGET_PRICE    precio <= precio objetivo
  OUT_OF_STOCK    (solo historial, no alerta)
  REMOVED         desapareció del catálogo (historial; alerta solo para P0)
  OFFICIAL_ANNOUNCEMENT
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

MX_TZ = ZoneInfo("America/Mexico_City")

from . import classify
from .db import now_iso, store_id
from .models import (AVAILABLE, BUYABLE, COMING_SOON, OUT_OF_STOCK, PREORDER, REMOVED, UNKNOWN,
                     Announcement, MonitorResult, Observation)


class Engine:
    def __init__(self, conn: sqlite3.Connection, settings):
        self.conn = conn
        self.s = settings
        e = settings.engine
        self.drop_pct = float(e.get("price_drop_alert_pct", 5))
        self.dedupe_min = int(e.get("dedupe_window_minutes", 180))
        self.confirm_oos = int(e.get("confirm_out_of_stock", 2))
        self.confirm_av = int(e.get("confirm_available", 1))
        self.missing_to_remove = int(e.get("missing_runs_to_remove", 2))

    # ------------------------------------------------------------------ util
    def expansions(self) -> list[str]:
        seeds = list(self.s.raw.get("seed_expansions", []))
        rows = self.conn.execute("SELECT DISTINCT expansion FROM official_announcements WHERE expansion IS NOT NULL")
        return seeds + [r["expansion"] for r in rows]

    def _product_for(self, obs: Observation) -> sqlite3.Row:
        exps = self.expansions()
        key = classify.match_key(obs.title, exps, obs.gtin)
        row = self.conn.execute("SELECT * FROM products WHERE match_key=?", (key,)).fetchone()
        if row:
            if row["status"] == "announced":
                self.conn.execute("UPDATE products SET status='active' WHERE id=?", (row["id"],))
            if not row["image_url"] and obs.image_url:
                self.conn.execute("UPDATE products SET image_url=? WHERE id=?", (obs.image_url, row["id"]))
            return row
        cat, _ = classify.category_of(obs.title)
        overrides = self.s.raw.get("priority_overrides")
        self.conn.execute(
            """INSERT INTO products(match_key,name,category,expansion,priority,ean,sku,image_url,status,created_at)
               VALUES(?,?,?,?,?,?,?,?, 'active', ?)""",
            (key, obs.title.strip(), cat, classify.expansion_of(obs.title, exps),
             classify.priority_of(obs.title, overrides), obs.gtin, obs.sku, obs.image_url, now_iso()))
        return self.conn.execute("SELECT * FROM products WHERE match_key=?", (key,)).fetchone()

    def _peer_prices(self, product_id: int, exclude_listing: int | None) -> list[float]:
        rows = self.conn.execute(
            "SELECT price FROM listings WHERE product_id=? AND price IS NOT NULL AND id IS NOT ? AND seller_type='first_party'",
            (product_id, exclude_listing)).fetchall()
        return [r["price"] for r in rows]

    def _alert(self, alert_type: str, *, product=None, store_code=None, listing_id=None, priority=None,
               message: str, url: str | None, dedupe: str) -> bool:
        since = (datetime.now(timezone.utc) - timedelta(minutes=self.dedupe_min)).replace(microsecond=0).isoformat()
        dup = self.conn.execute("SELECT 1 FROM alerts WHERE dedupe_key=? AND timestamp>=?", (dedupe, since)).fetchone()
        if dup:
            return False
        self.conn.execute(
            """INSERT INTO alerts(product_id,store_id,listing_id,alert_type,priority,message,url,dedupe_key,timestamp)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (product["id"] if product else None, store_id(self.conn, store_code) if store_code else None,
             listing_id, alert_type, priority, message, url, dedupe, now_iso()))
        return True

    # ------------------------------------------------------------------ main
    def process(self, store_code: str, result: MonitorResult, *, bootstrap: bool | None = None) -> list[str]:
        """Procesa una corrida. En la primera corrida exitosa de una tienda (bootstrap) solo guarda estado
        sin alertar, para no recibir cientos de alertas de productos que ya existían."""
        sid = store_id(self.conn, store_code)
        if bootstrap is None:
            bootstrap = self.conn.execute("SELECT successful_runs FROM stores WHERE id=?", (sid,)).fetchone()[0] == 0
        events: list[str] = []
        self.conn.execute("BEGIN")
        try:
            for ann in result.announcements:
                events += self._process_announcement(ann, store_code, bootstrap)
            seen: set[str] = set()
            for obs in result.observations:
                seen.add(obs.external_id)
                events += self._process_observation(sid, obs, bootstrap)
            if result.complete:
                events += self._process_missing(sid, store_code, seen, bootstrap)
            for u in result.discovered_urls:
                self.conn.execute("INSERT OR IGNORE INTO watch_urls(store_id,url,origin,created_at) VALUES(?,?,?,?)",
                                  (sid, u, "sitemap", now_iso()))
            self.conn.execute(
                "UPDATE stores SET monitoring_status='ok', last_run_at=?, last_success_at=?, last_error=NULL, "
                "successful_runs=successful_runs+1 WHERE id=?", (now_iso(), now_iso(), sid))
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return events

    def _process_observation(self, sid: int, obs: Observation, bootstrap: bool) -> list[str]:
        ts = now_iso()
        product = self._product_for(obs)
        cur = self.conn.execute("SELECT * FROM listings WHERE store_id=? AND external_id=?",
                                (sid, obs.external_id)).fetchone()
        peers = self._peer_prices(product["id"], cur["id"] if cur else None)
        grade, _ = classify.grade_seller(obs.seller_type, obs.seller_reputation, obs.price, peers)
        events: list[str] = []
        prio = product["priority"]

        if cur is None:
            self.conn.execute(
                """INSERT INTO listings(product_id,store_id,external_id,url,title,seller,seller_type,seller_grade,price,
                   currency,shipping_cost,availability,image_url,gtin,first_seen,last_checked,last_changed)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (product["id"], sid, obs.external_id, obs.url, obs.title, obs.seller, obs.seller_type, grade,
                 obs.price, obs.currency, obs.shipping_cost, obs.availability, obs.image_url, obs.gtin, ts, ts, ts))
            lid = self.conn.execute("SELECT id FROM listings WHERE store_id=? AND external_id=?",
                                    (sid, obs.external_id)).fetchone()["id"]
            if obs.price is not None:
                self.conn.execute("INSERT INTO price_history(listing_id,price,timestamp) VALUES(?,?,?)", (lid, obs.price, ts))
            self.conn.execute("INSERT INTO stock_history(listing_id,availability,timestamp) VALUES(?,?,?)",
                              (lid, obs.availability, ts))
            if not bootstrap:
                kind = "PREORDER" if obs.availability == PREORDER else "NEW_LISTING"
                if self._alert(kind, product=product, store_code=obs.store_code, listing_id=lid, priority=prio,
                               message=self._msg(kind, obs, prio, grade), url=obs.url, dedupe=f"{kind}:{lid}"):
                    events.append(kind)
                events += self._check_target(product, obs, lid, prio, grade)
            return events

        lid = cur["id"]
        updates = {"last_checked": ts, "title": obs.title, "url": obs.url, "seller": obs.seller,
                   "seller_type": obs.seller_type, "seller_grade": grade, "missing_runs": 0}
        if obs.image_url:
            updates["image_url"] = obs.image_url
        if obs.shipping_cost is not None:
            updates["shipping_cost"] = obs.shipping_cost

        # ---- precio
        if obs.price is not None and obs.price != cur["price"]:
            self.conn.execute("INSERT INTO price_history(listing_id,price,timestamp) VALUES(?,?,?)", (lid, obs.price, ts))
            updates["price"] = obs.price
            if not bootstrap and cur["price"]:
                drop = (cur["price"] - obs.price) / cur["price"] * 100
                if drop >= self.drop_pct:
                    if self._alert("PRICE_DROP", product=product, store_code=obs.store_code, listing_id=lid,
                                   priority=prio, message=self._msg("PRICE_DROP", obs, prio, grade, old_price=cur["price"]),
                                   url=obs.url, dedupe=f"PRICE_DROP:{lid}:{obs.price}"):
                        events.append("PRICE_DROP")
                events += self._check_target(product, obs, lid, prio, grade)

        # ---- disponibilidad (con confirmación anti falsos positivos)
        new, old = obs.availability, cur["availability"]
        if new != UNKNOWN and new != old:
            needed = self.confirm_oos if new == OUT_OF_STOCK else self.confirm_av
            count = cur["pending_count"] + 1 if cur["pending_availability"] == new else 1
            if count >= needed:
                updates.update(availability=new, pending_availability=None, pending_count=0, last_changed=ts)
                self.conn.execute("INSERT INTO stock_history(listing_id,availability,timestamp) VALUES(?,?,?)",
                                  (lid, new, ts))
                kind = self._transition_kind(old, new)
                if kind and not bootstrap:
                    if self._alert(kind, product=product, store_code=obs.store_code, listing_id=lid, priority=prio,
                                   message=self._msg(kind, obs, prio, grade), url=obs.url, dedupe=f"{kind}:{lid}"):
                        events.append(kind)
            else:
                updates.update(pending_availability=new, pending_count=count)
        elif new == old:
            updates.update(pending_availability=None, pending_count=0)

        sets = ", ".join(f"{k}=?" for k in updates)
        self.conn.execute(f"UPDATE listings SET {sets} WHERE id=?", (*updates.values(), lid))
        return events

    @staticmethod
    def _transition_kind(old: str, new: str) -> str | None:
        if new == AVAILABLE and old == PREORDER:
            return "PREORDER_TO_AVAILABLE"
        if new == AVAILABLE and old in (OUT_OF_STOCK, COMING_SOON, REMOVED, UNKNOWN):
            return "RESTOCK"
        if new == PREORDER and old in (OUT_OF_STOCK, COMING_SOON, REMOVED, UNKNOWN):
            return "PREORDER"
        return None

    def _check_target(self, product, obs: Observation, lid: int, prio: str, grade: str) -> list[str]:
        target = product["target_price"]
        if target and obs.price is not None and obs.price <= target and obs.availability in BUYABLE:
            msg = self._msg("TARGET_PRICE", obs, prio, grade, target=target)
            if self._alert("TARGET_PRICE", product=product, store_code=obs.store_code, listing_id=lid, priority=prio,
                           message=msg, url=obs.url, dedupe=f"TARGET:{lid}:{obs.price}"):
                return ["TARGET_PRICE"]
        return []

    def _process_missing(self, sid: int, store_code: str, seen: set[str], bootstrap: bool) -> list[str]:
        events = []
        rows = self.conn.execute(
            "SELECT l.*, p.priority FROM listings l JOIN products p ON p.id=l.product_id "
            "WHERE l.store_id=? AND l.availability!='removed'", (sid,)).fetchall()
        for r in rows:
            if r["external_id"] in seen:
                continue
            missing = r["missing_runs"] + 1
            if missing >= self.missing_to_remove:
                ts = now_iso()
                self.conn.execute("UPDATE listings SET availability='removed', missing_runs=?, last_changed=? WHERE id=?",
                                  (missing, ts, r["id"]))
                self.conn.execute("INSERT INTO stock_history(listing_id,availability,timestamp) VALUES(?,?,?)",
                                  (r["id"], REMOVED, ts))
                events.append("REMOVED")
            else:
                self.conn.execute("UPDATE listings SET missing_runs=? WHERE id=?", (missing, r["id"]))
        return events

    def _process_announcement(self, ann: Announcement, store_code: str, bootstrap: bool) -> list[str]:
        exists = self.conn.execute("SELECT 1 FROM official_announcements WHERE official_url=?",
                                   (ann.official_url,)).fetchone()
        if exists:
            return []
        self.conn.execute(
            """INSERT INTO official_announcements(title,expansion,announcement_date,release_date,official_url,
               products_announced,created_at) VALUES(?,?,?,?,?,?,?)""",
            (ann.title, ann.expansion, ann.announcement_date, ann.release_date, ann.official_url,
             json.dumps(ann.products, ensure_ascii=False), now_iso()))
        # Crear productos "anunciados" para que los monitores de tiendas los busquen.
        for pname in ann.products:
            key = classify.match_key(pname, self.expansions())
            self.conn.execute(
                """INSERT OR IGNORE INTO products(match_key,name,category,expansion,priority,official_release_date,
                   status,created_at) VALUES(?,?,?,?,?,?, 'announced', ?)""",
                (key, pname, classify.category_of(pname)[0], ann.expansion, classify.priority_of(pname),
                 ann.release_date, now_iso()))
        if bootstrap:
            return []
        lines = [f"POKÉRADAR MX — NUEVO ANUNCIO OFICIAL", "", ann.title]
        if ann.expansion:
            lines.append(f"Expansión: {ann.expansion}")
        if ann.release_date:
            lines.append(f"Fecha de lanzamiento: {ann.release_date}")
        if ann.products:
            lines.append("Productos: " + ", ".join(ann.products))
        lines += ["Fuente: The Pokémon Company (press.pokemon.com) — Confianza: Alta"]
        prio = "P0" if classify.is_anniversary(ann.title) else "P1"
        self._alert("OFFICIAL_ANNOUNCEMENT", store_code=store_code, priority=prio, message="\n".join(lines),
                    url=ann.official_url, dedupe=f"ANN:{ann.official_url}")
        return ["OFFICIAL_ANNOUNCEMENT"]

    # ------------------------------------------------------------------ mensajes
    TITLES = {
        "RESTOCK": "RESTOCK DETECTADO", "NEW_LISTING": "NUEVA PUBLICACIÓN", "PREORDER": "PREVENTA DETECTADA",
        "PREORDER_TO_AVAILABLE": "PREVENTA → DISPONIBLE", "PRICE_DROP": "BAJA DE PRECIO",
        "TARGET_PRICE": "PRECIO OBJETIVO ALCANZADO",
    }
    STATUS = {AVAILABLE: "Disponible", OUT_OF_STOCK: "Agotado", PREORDER: "Preventa", COMING_SOON: "Próximamente",
              REMOVED: "Retirado", UNKNOWN: "Desconocido"}
    CONFIDENCE = {"A": "Alta", "B": "Alta", "C": "Media", "D": "Baja", "E": "Muy baja (sospechosa)"}

    def _msg(self, kind: str, obs: Observation, prio: str, grade: str, old_price=None, target=None) -> str:
        store_name = self.s.stores.get(obs.store_code, {}).get("name", obs.store_code)
        price = f"${obs.price:,.0f} {obs.currency}" if obs.price is not None else "N/D"
        if old_price:
            price += f" (antes ${old_price:,.0f})"
        lines = [f"POKÉRADAR MX — {self.TITLES.get(kind, kind)}", "",
                 f"Producto: {obs.title}", f"Tienda: {store_name}", f"Precio: {price}"]
        if target:
            lines.append(f"Precio objetivo: ${target:,.0f} MXN")
        lines += [f"Vendedor: {obs.seller or store_name}", f"Estado: {self.STATUS.get(obs.availability, obs.availability)}",
                  f"Prioridad: {prio}", f"Confianza de la fuente: {self.CONFIDENCE.get(grade, 'N/D')} ({grade})",
                  f"Hora de detección: {datetime.now(MX_TZ).strftime('%H:%M')}"]
        return "\n".join(lines)
