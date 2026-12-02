"""Presentación: textos de Telegram (HTML) y la página de estado para el iPhone."""
from __future__ import annotations

import html
import re
from datetime import datetime
from zoneinfo import ZoneInfo

MX = ZoneInfo("America/Mexico_City")

CATEGORY_ES = {
    "ultra_premium_collection": "Ultra Premium Collection",
    "booster_box": "Booster Box (caja de sobres)",
    "booster_bundle": "Booster Bundle",
    "elite_trainer_box": "Elite Trainer Box",
    "collection_box": "Colección / caja especial",
    "blister": "Blister",
    "tin": "Lata (tin)",
    "multipack": "Multipack",
    "booster_pack": "Sobre",
    "other": "Otro producto TCG",
}
PRIORITY_ES = {"P0": "🔥 Edición especial / aniversario", "P1": "⭐ Caja grande", "P2": "📦 ETB / colección",
               "P3": "Producto chico"}
KIND = {
    "RESTOCK": ("🚨", "RESTOCK — volvió a haber"),
    "NEW_LISTING": ("🆕", "NUEVO EN TIENDA"),
    "PREORDER": ("📅", "PREVENTA ABIERTA"),
    "PREORDER_TO_AVAILABLE": ("✅", "YA DISPONIBLE (era preventa)"),
    "PRICE_DROP": ("💸", "BAJÓ DE PRECIO"),
    "TARGET_PRICE": ("🎯", "PRECIO OBJETIVO"),
}
AVAIL_ES = {"available": "Disponible", "out_of_stock": "Agotado", "preorder": "Preventa",
            "coming_soon": "Próximamente", "removed": "Retirado", "unknown": "Sin dato"}


def esc(s) -> str:
    return html.escape(str(s or ""), quote=False)


def money(v) -> str:
    return "—" if v is None else f"${v:,.0f}"


def strip_tags(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s or ""))


def alert_html(kind: str, *, title: str, store: str, price, old_price=None, target=None, category: str,
               priority: str, seller: str | None, direct: bool) -> str:
    icon, label = KIND.get(kind, ("🔔", kind))
    p = f"<b>{money(price)} MXN</b>"
    if old_price:
        p += f"  <s>{money(old_price)}</s>"
    lines = [f"{icon} <b>{esc(label)}</b>", f"🏬 <b>{esc(store)}</b>", "", f"<b>{esc(title)}</b>", "",
             f"💰 {p}"]
    if target:
        lines.append(f"🎯 Tu objetivo: {money(target)}")
    lines.append(f"📦 {esc(CATEGORY_ES.get(category, category))} · {esc(PRIORITY_ES.get(priority, priority))}")
    if direct:
        lines.append(f"✅ <b>Venta directa de {esc(seller or store)}</b> (no revendedor)")
    else:
        lines.append(f"⚠️ Vendedor: {esc(seller)}")
    lines.append(f"🕑 {datetime.now(MX).strftime('%H:%M')}")
    return "\n".join(lines)


def announcement_html(title, expansion, release_date, products) -> str:
    lines = ["📣 <b>ANUNCIO OFICIAL POKÉMON</b>", "", f"<b>{esc(title)}</b>"]
    if expansion:
        lines.append(f"🃏 Expansión: {esc(expansion)}")
    if release_date:
        lines.append(f"📅 Lanzamiento: {esc(release_date)}")
    if products:
        lines.append("📦 Productos: " + esc(", ".join(products)))
    lines += ["", "Ya lo estoy buscando en todas las tiendas."]
    return "\n".join(lines)


# ------------------------------------------------------------------ consultas comunes
def available_by_store(conn, priorities=("P0", "P1", "P2")):
    q = ",".join("?" * len(priorities))
    rows = conn.execute(f"""
        SELECT l.*, p.priority, p.category, s.name store_name, s.code store_code
        FROM listings l JOIN products p ON p.id=l.product_id JOIN stores s ON s.id=l.store_id
        WHERE l.availability IN ('available','preorder') AND l.seller_type IN ('first_party','official_store')
          AND p.priority IN ({q})
        ORDER BY CASE s.code WHEN 'liverpool' THEN 0 WHEN 'walmart' THEN 1 ELSE 2 END, s.name, p.priority, l.price""",
        priorities).fetchall()
    out: dict[str, list] = {}
    for r in rows:
        out.setdefault(r["store_name"].split(" —")[0], []).append(r)
    return out


def summary_html(conn, site_url: str | None) -> str:
    groups = available_by_store(conn, ("P0", "P1", "P2", "P3"))
    total = sum(len(v) for v in groups.values())
    lines = ["📡 <b>POKÉRADAR MX</b>", "Solo venta directa de las tiendas · cajas grandes y especiales", ""]
    if not groups:
        lines.append("Ahora mismo no hay cajas grandes disponibles en venta directa.")
    else:
        lines.append(f"<b>Disponible ahora ({total}):</b>")
        for store, items in groups.items():
            star = "⭐ " if store in ("Liverpool", "Walmart México") else ""
            lines.append(f"\n🏬 {star}<b>{esc(store)}</b>")
            for it in items[:6]:
                tag = "📅 " if it["availability"] == "preorder" else ""
                lines.append(f"• {tag}<a href=\"{esc(it['url'])}\">{esc(it['title'][:70])}</a> — {money(it['price'])}")
            if len(items) > 6:
                lines.append(f"  …y {len(items) - 6} más")
    stores = conn.execute("SELECT name, monitoring_status FROM stores WHERE monitoring_status!='disabled' "
                          "AND NOT (method='mercadolibre_api' AND monitoring_status='pending') ORDER BY name").fetchall()
    icon = {"ok": "🟢", "error": "🟡", "blocked": "🔴", "pending": "⚪"}
    lines += ["", "<b>Tiendas vigiladas:</b> " + "  ".join(f"{icon.get(s['monitoring_status'], '⚪')} {esc(s['name'].split(' —')[0])}" for s in stores)]
    if site_url:
        lines += ["", f"👉 <a href=\"{esc(site_url)}\">Ver todo en la página</a>"]
    return "\n".join(lines)


# ------------------------------------------------------------------ página de estado
PAGE_CSS = """
:root{--bg:#0b0d12;--card:#151922;--line:#232a36;--t:#eef0f4;--m:#8d94a5;--y:#ffcb05;--b:#3d7dca;--g:#2ecc71;--r:#ff5a4e;--o:#ff9f43}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--t);font:16px/1.45 -apple-system,BlinkMacSystemFont,"SF Pro Text",Roboto,sans-serif;padding:env(safe-area-inset-top) 0 40px}
header{padding:22px 16px 10px;background:linear-gradient(160deg,#1d3d78 0%,#0b0d12 75%)}
h1{margin:0;font-size:26px;letter-spacing:-.3px}h1 b{color:var(--y)}
.sub{color:#c9d3ea;font-size:14px;margin-top:4px}.upd{color:var(--m);font-size:13px;margin-top:8px}
.kpis{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;padding:12px 16px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:12px;text-align:center}
.kpi b{display:block;font-size:26px}.kpi span{color:var(--m);font-size:12px}
main{max-width:760px;margin:0 auto;padding:0 16px}
h2{font-size:13px;color:var(--m);text-transform:uppercase;letter-spacing:.8px;margin:26px 2px 10px}
.store{background:var(--card);border:1px solid var(--line);border-radius:18px;margin-bottom:12px;overflow:hidden}
.store.fav{border-color:var(--y);box-shadow:0 0 0 1px rgba(255,203,5,.25)}
.store>summary{list-style:none;display:flex;justify-content:space-between;align-items:center;padding:14px 16px;font-weight:700;font-size:17px;cursor:pointer}
.store>summary::-webkit-details-marker{display:none}
.count{background:var(--g);color:#06210f;border-radius:999px;padding:2px 10px;font-size:14px}
.count.zero{background:#2a303c;color:var(--m)}
.item{display:flex;gap:12px;padding:12px 16px;border-top:1px solid var(--line);text-decoration:none;color:inherit;align-items:center}
.item img{width:64px;height:64px;object-fit:contain;background:#fff;border-radius:12px;flex:none}
.noimg{width:64px;height:64px;border-radius:12px;background:#232a36;flex:none;display:grid;place-items:center;font-size:26px}
.info{flex:1;min-width:0}.title{font-weight:600;font-size:15px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.meta{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px;align-items:center}
.price{font-weight:800;font-size:17px;color:var(--y)}
.chip{font-size:11px;padding:2px 8px;border-radius:999px;background:#232a36;color:#c9d3ea;white-space:nowrap}
.chip.P0{background:var(--r);color:#fff}.chip.P1{background:var(--o);color:#1d1100}.chip.pre{background:var(--b);color:#fff}
.chip.ok{background:#173a26;color:var(--g)}.chip.off{background:#3a1a1a;color:#ff8f87}
.go{color:var(--m);font-size:22px}
.empty{padding:14px 16px;color:var(--m);border-top:1px solid var(--line);font-size:14px}
.row{display:flex;justify-content:space-between;gap:10px;padding:10px 16px;border-top:1px solid var(--line);font-size:14px}
.row .m{color:var(--m)}
.alert{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 14px;margin-bottom:8px;font-size:14px;white-space:pre-line}
.alert a{color:var(--y)}
.note{color:var(--m);font-size:13px;padding:4px 2px}
footer{color:var(--m);font-size:12px;text-align:center;margin-top:30px}
"""


def _item_html(r) -> str:
    img = f'<img src="{esc(r["image_url"])}" alt="" loading="lazy">' if r["image_url"] else '<div class="noimg">🃏</div>'
    chips = [f'<span class="chip {esc(r["priority"])}">{esc(CATEGORY_ES.get(r["category"], r["category"]))}</span>']
    if r["availability"] == "preorder":
        chips.append('<span class="chip pre">Preventa</span>')
    elif r["availability"] == "available":
        chips.append('<span class="chip ok">Disponible</span>')
    else:
        chips.append(f'<span class="chip off">{esc(AVAIL_ES.get(r["availability"], r["availability"]))}</span>')
    return (f'<a class="item" href="{esc(r["url"])}" target="_blank" rel="noopener">{img}<div class="info">'
            f'<div class="title">{esc(r["title"])}</div><div class="meta"><span class="price">{money(r["price"])}</span>'
            f'{"".join(chips)}</div></div><span class="go">›</span></a>')


def render_site(conn, settings) -> str:
    now = datetime.now(MX).strftime("%d/%m/%Y %H:%M")
    stores = conn.execute("SELECT * FROM stores ORDER BY CASE WHEN source_type='official_news' THEN 1 ELSE 0 END, name").fetchall()
    rows = conn.execute("""
        SELECT l.*, p.priority, p.category FROM listings l JOIN products p ON p.id=l.product_id
        WHERE l.seller_type IN ('first_party','official_store') AND l.availability!='removed'
        ORDER BY CASE l.availability WHEN 'available' THEN 0 WHEN 'preorder' THEN 1 ELSE 2 END, p.priority, l.price
    """).fetchall()
    # Productos chicos (P3) solo se muestran en tiendas marcadas para "avisar de todo" (Liverpool, Walmart).
    show_all = {r["id"] for r in stores if settings.stores.get(r["code"], {}).get("alert_min_priority") == "P3"}
    rows = [r for r in rows if r["priority"] != "P3" or r["store_id"] in show_all]
    by_store: dict[int, list] = {}
    for r in rows:
        by_store.setdefault(r["store_id"], []).append(r)
    buyable = [r for r in rows if r["availability"] in ("available", "preorder")]
    restocks = conn.execute("SELECT COUNT(*) FROM alerts WHERE alert_type IN ('RESTOCK','PREORDER','PREORDER_TO_AVAILABLE','NEW_LISTING') "
                            "AND datetime(timestamp)>=datetime('now','-1 day')").fetchone()[0]
    watching = sum(1 for s in stores if s["monitoring_status"] not in ("disabled",) and s["source_type"] != "official_news")

    parts = [f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="theme-color" content="#0b0d12">
<meta http-equiv="refresh" content="300"><title>PokéRadar MX</title><style>{PAGE_CSS}</style></head><body>
<header><h1>Poké<b>Radar</b> MX</h1>
<div class="sub">Solo venta directa de cada tienda · cajas grandes, ETB y ediciones especiales</div>
<div class="upd">Actualizado: {now} (hora CDMX) · se revisa cada ~10 min</div></header>
<div class="kpis"><div class="kpi"><b>{len(buyable)}</b><span>disponibles ahora</span></div>
<div class="kpi"><b>{restocks}</b><span>novedades 24 h</span></div>
<div class="kpi"><b>{watching}</b><span>tiendas vigiladas</span></div></div><main>
<h2>¿Dónde hay? — por tienda</h2>"""]
    def order(s):
        featured = settings.stores.get(s["code"], {}).get("featured")
        n = sum(1 for r in by_store.get(s["id"], []) if r["availability"] in ("available", "preorder"))
        return (featured or 99, -n, s["monitoring_status"] == "disabled", s["name"])
    for s in sorted(stores, key=order):
        if s["source_type"] == "official_news":
            continue
        items = by_store.get(s["id"], [])
        n_av = sum(1 for r in items if r["availability"] in ("available", "preorder"))
        disabled = s["monitoring_status"] == "disabled"
        status = {"ok": "", "error": " · ⚠️ sin respuesta", "blocked": " · ⛔ bloqueada", "pending": " · iniciando"}.get(
            s["monitoring_status"], "")
        star = "⭐ " if settings.stores.get(s["code"], {}).get("featured") else ""
        parts.append(f'<details class="store{" fav" if star else ""}" {"open" if n_av or star else ""}><summary><span>{star}{esc(s["name"].split(" —")[0])}'
                     f'<span class="note">{esc(status)}</span></span><span class="count {"zero" if not n_av else ""}">'
                     f'{n_av if not disabled else "—"}</span></summary>')
        avail = [r for r in items if r["availability"] in ("available", "preorder")]
        if avail:
            parts += [_item_html(r) for r in avail]
        elif disabled:
            links = settings.stores.get(s["code"], {}).get("quick_links", [])
            why = {"amazon": "Se vigila con Keepa (solo vendido por Amazon).",
                   "palacio": "Su sitio bloquea revisiones automáticas (Cloudflare).",
                   "sams": "Sam's prohíbe revisar su buscador y pide verificar identidad a los robots."}.get(s["code"], "Revisión manual.")
            parts.append(f'<div class="empty">{esc(why)} {"".join(f"<a href={chr(34)}{esc(u)}{chr(34)} style=color:var(--y)>Abrir tienda</a>" for u in links[:1])}</div>')
        else:
            parts.append('<div class="empty">Nada en venta directa ahora mismo. Te aviso en cuanto llegue.</div>')
        sold_out = [r for r in items if r["availability"] not in ("available", "preorder")]
        if sold_out:
            parts.append(f'<div class="empty">Agotados que estoy vigilando: {len(sold_out)}</div>')
            parts += [_item_html(r) for r in sold_out[:8]]
        parts.append("</details>")

    ann = conn.execute("SELECT * FROM official_announcements ORDER BY COALESCE(release_date, announcement_date) DESC LIMIT 6").fetchall()
    if ann:
        parts.append('<h2>Anuncios oficiales de Pokémon</h2><div class="store">')
        for a in ann:
            parts.append(f'<a class="row" href="{esc(a["official_url"])}" target="_blank" rel="noopener"><span>{esc(a["title"][:90])}</span>'
                         f'<span class="m">{esc(a["release_date"] or a["announcement_date"] or "")}</span></a>')
        parts.append("</div>")
    al = conn.execute("SELECT * FROM alerts WHERE alert_type NOT IN ('REPORT','TEST','HELLO','SUMMARY') "
                      "ORDER BY id DESC LIMIT 12").fetchall()
    if al:
        parts.append("<h2>Últimas alertas</h2>")
        for a in al:
            link = f'\n<a href="{esc(a["url"])}" target="_blank" rel="noopener">Abrir producto ›</a>' if a["url"] else ""
            parts.append(f'<div class="alert">{esc(strip_tags(a["message"]))}{link}</div>')
    parts.append('<footer>PokéRadar MX · solo detecta y avisa, nunca compra.<br>Revendedores y productos chicos '
                 '(sobres sueltos, blisters) no se muestran.</footer></main></body></html>')
    return "".join(parts)
