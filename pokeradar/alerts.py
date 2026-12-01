"""Envío de alertas: Telegram (recomendado para iPhone: push instantáneo, gratis) y correo (SMTP/Gmail)."""
from __future__ import annotations

import re
import smtplib
from email.message import EmailMessage

import httpx

from .db import now_iso
from .present import strip_tags


def send_telegram(settings, text: str, url: str | None = None) -> None:
    payload = {"chat_id": settings.telegram_chat_id, "text": text, "parse_mode": "HTML",
               "link_preview_options": {"is_disabled": True}}
    if url:
        payload["reply_markup"] = {"inline_keyboard": [[{"text": "🛒 Abrir en la tienda", "url": url}]]}
    r = httpx.post(f"https://api.telegram.org/bot{settings.telegram_token}/sendMessage", json=payload, timeout=15)
    r.raise_for_status()


def send_email(settings, subject: str, text: str, url: str | None = None) -> None:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.smtp_user
    msg["To"] = settings.email_to
    msg.set_content(strip_tags(text) + (f"\n\nENLACE: {url}" if url else ""))
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as s:
        s.starttls()
        s.login(settings.smtp_user, settings.smtp_password)
        s.send_message(msg)


def channels(settings) -> list[str]:
    ch = []
    if settings.telegram_token and settings.telegram_chat_id:
        ch.append("telegram")
    if settings.smtp_host and settings.smtp_user and settings.email_to:
        ch.append("email")
    return ch


# Correo solo para lo importante (evita saturar la bandeja); Telegram recibe todo.
EMAIL_TYPES = {"RESTOCK", "PREORDER", "PREORDER_TO_AVAILABLE", "TARGET_PRICE", "OFFICIAL_ANNOUNCEMENT"}
EMAIL_PRIORITIES = {"P0", "P1"}


def dispatch_pending(conn, settings, log=print) -> int:
    # Reintenta también las que fallaron en la última hora (p. ej. Telegram caído o token corregido).
    rows = conn.execute("SELECT * FROM alerts WHERE (status='pending' OR (status='failed' AND "
                        "datetime(timestamp)>=datetime('now','-1 hour'))) ORDER BY "
                        "CASE priority WHEN 'P0' THEN 0 WHEN 'P1' THEN 1 WHEN 'P2' THEN 2 ELSE 3 END, id").fetchall()
    sent = 0
    ch = channels(settings)
    for a in rows:
        ok = True
        if not ch:
            log("\n" + strip_tags(a["message"]) + (f"\nENLACE: {a['url']}" if a["url"] else "") + "\n")
        if "telegram" in ch:
            try:
                send_telegram(settings, a["message"], a["url"])
            except Exception as exc:
                ok = False
                tok = settings.telegram_token or ""
                ok_fmt = bool(re.fullmatch(r"\d{6,}:[A-Za-z0-9_-]{30,}", tok))
                log(f"[alerts] Telegram falló: {exc} | token con formato válido: {'sí' if ok_fmt else 'NO'} "
                    f"(longitud {len(tok)}) | chat_id numérico: {'sí' if (settings.telegram_chat_id or '').lstrip('-').isdigit() else 'NO'}")
        if "email" in ch and a["alert_type"] in EMAIL_TYPES and (a["priority"] in EMAIL_PRIORITIES
                                                                 or a["alert_type"] == "TARGET_PRICE"):
            try:
                send_email(settings, "PokéRadar MX — " + strip_tags(a["message"].splitlines()[0]), a["message"], a["url"])
            except Exception as exc:
                ok = False
                log(f"[alerts] Email falló: {exc}")
        conn.execute("UPDATE alerts SET status=? WHERE id=?", ("sent" if ok else "failed", a["id"]))
        sent += ok
    return sent


def build_report(conn, hours: int = 24) -> str:
    since_sql = f"datetime('now','-{int(hours)} hours')"

    def count(t):
        return conn.execute(f"SELECT COUNT(*) FROM alerts WHERE alert_type=? AND datetime(timestamp)>={since_sql}",
                            (t,)).fetchone()[0]

    title = "DIARIO" if hours <= 24 else "SEMANAL"
    lines = [f"POKÉRADAR MX — REPORTE {title}", ""]
    for t, label in [("RESTOCK", "Restocks"), ("NEW_LISTING", "Nuevas publicaciones"), ("PREORDER", "Preventas"),
                     ("PRICE_DROP", "Bajas de precio"), ("OFFICIAL_ANNOUNCEMENT", "Anuncios oficiales")]:
        lines.append(f"{label}: {count(t)}")
    oos = conn.execute(f"SELECT COUNT(*) FROM stock_history h JOIN listings l ON l.id=h.listing_id "
                       f"WHERE h.availability='out_of_stock' AND h.timestamp>l.first_seen "
                       f"AND datetime(h.timestamp)>={since_sql}").fetchone()[0]
    lines.append(f"Se agotaron: {oos}")
    best = conn.execute(
        "SELECT p.name, MIN(l.price) price, s.name store FROM listings l JOIN products p ON p.id=l.product_id "
        "JOIN stores s ON s.id=l.store_id WHERE l.availability IN ('available','preorder') AND l.price IS NOT NULL "
        "AND p.priority IN ('P0','P1','P2') GROUP BY p.id ORDER BY p.priority, price LIMIT 8").fetchall()
    if best:
        lines += ["", "Mejores precios disponibles:"] + [f"• {b['name']} — ${b['price']:,.0f} ({b['store']})" for b in best]
    upcoming = conn.execute(
        "SELECT title, release_date FROM official_announcements WHERE release_date>=date('now') "
        "ORDER BY release_date LIMIT 5").fetchall()
    if upcoming:
        lines += ["", "Próximos lanzamientos oficiales:"] + [f"• {u['release_date']}: {u['title']}" for u in upcoming]
    stale = conn.execute("SELECT name, monitoring_status FROM stores WHERE monitoring_status IN ('error','blocked')").fetchall()
    if stale:
        lines += ["", "Fuentes con problemas:"] + [f"• {s['name']}: {s['monitoring_status']}" for s in stale]
    lines.append(f"\nGenerado: {now_iso()}")
    return "\n".join(lines)
