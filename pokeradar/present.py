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
               priority: str, seller: str | None, direct: bool, availability: str = "available",
               note: str | None = None) -> str:
    icon, label = KIND.get(kind, ("🔔", kind))
    p = f"<b>{money(price)} MXN</b>"
    if old_price:
        p += f"  <s>{money(old_price)}</s>"
    lines = [f"{icon} <b>{esc(label)}</b>", f"🏬 <b>{esc(store)}</b>", "", f"<b>{esc(title)}</b>", "",
             f"💰 {p}"]
    if target:
        lines.append(f"🎯 Tu objetivo: {money(target)}")
    lines.append(f"📦 {esc(CATEGORY_ES.get(category, category))} · {esc(PRIORITY_ES.get(priority, priority))}")
    if availability == "unknown":
        lines.append("❔ Apareció en la tienda oficial, pero no puedo confirmar existencias: revisa antes de ir.")
    if note:
        lines.append(f"📍 {esc(note)}")
    if direct:
        lines.append(f"✅ <b>Venta directa de {esc(seller or store)}</b> (no revendedor)")
    else:
        lines.append(f"⚠️ Vendedor: {esc(seller)}")
    lines.append(f"🕑 {datetime.now(MX).strftime('%H:%M')}")
    return "\n".join(lines)


def deal_html(*, title, store, price, ref, ref_src, category, preorder, prev_price=None) -> str:
    diff = (price - ref) / ref * 100
    vs = f"{abs(diff):.0f}% {'abajo' if diff < 0 else 'arriba'} del retail" if abs(diff) >= 1 else "igual al retail"
    p = f"💰 <b>{money(price)} MXN</b>"
    if prev_price:
        p += f"  <s>{money(prev_price)}</s> (bajó {(prev_price - price) / prev_price * 100:.0f}%)"
    lines = ["💎 <b>DESCUENTO EN REVENDEDOR</b>", f"🏬 <b>{esc(store)}</b>", "", f"<b>{esc(title)}</b>", "",
             p + (" · preventa" if preorder else ""),
             f"📊 Retail de referencia: {money(ref)} ({esc(ref_src)}) → <b>{esc(vs)}</b>",
             f"📦 {esc(CATEGORY_ES.get(category, category))}",
             "⚠️ Es revendedor, no venta directa. Revisa condiciones antes de comprar.",
             f"🕑 {datetime.now(MX).strftime('%H:%M')}"]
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
.kpi{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:12px;text-align:center;color:var(--t);font:inherit}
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
.card-list{background:var(--card);border:1px solid var(--line);border-radius:18px;overflow:hidden}
.row{display:flex;justify-content:space-between;gap:10px;padding:10px 16px;border-top:1px solid var(--line);font-size:14px}
.row .m{color:var(--m)}
.alert{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 14px;margin-bottom:8px;font-size:14px;white-space:pre-line}
.alert a{color:var(--y)}
.note{color:var(--m);font-size:13px;padding:4px 2px}
footer{color:var(--m);font-size:12px;text-align:center;margin-top:30px}
"""


CAT_GROUP = {  # agrupación para los filtros rápidos
    "ultra_premium_collection": "upc", "booster_box": "box", "booster_bundle": "bundle",
    "elite_trainer_box": "etb", "collection_box": "coleccion",
}


def _item_html(r, is_new: bool, store_code: str) -> str:
    img = f'<img src="{esc(r["image_url"])}" alt="" loading="lazy">' if r["image_url"] else '<div class="noimg">🃏</div>'
    chips = []
    if is_new:
        chips.append('<span class="chip new">🆕 Nuevo</span>')
    chips.append(f'<span class="chip {esc(r["priority"])}">{esc(CATEGORY_ES.get(r["category"], r["category"]))}</span>')
    if r["availability"] == "preorder":
        chips.append('<span class="chip pre">Preventa</span>')
    elif r["availability"] == "available":
        chips.append('<span class="chip ok">Disponible</span>')
    elif r["availability"] == "unknown":
        chips.append('<span class="chip">Sin confirmar existencias</span>')
    else:
        chips.append(f'<span class="chip off">{esc(AVAIL_ES.get(r["availability"], r["availability"]))}</span>')
    avail = ("pre" if r["availability"] == "preorder" else "av" if r["availability"] == "available"
             else "unk" if r["availability"] == "unknown" else "out")
    return (f'<a class="item" href="{esc(r["url"])}" target="_blank" rel="noopener" data-store="{esc(store_code)}" '
            f'data-avail="{avail}" data-cat="{CAT_GROUP.get(r["category"], "otro")}" data-new="{1 if is_new else 0}" '
            f'data-q="{esc((r["title"] or "").lower())}">{img}<div class="info">'
            f'<div class="title">{esc(r["title"])}</div><div class="meta"><span class="price">{money(r["price"])}</span>'
            f'{"".join(chips)}</div></div><span class="go">›</span></a>')


FILTER_CSS = """
.kpi{cursor:pointer;transition:transform .1s,border-color .15s}.kpi:active{transform:scale(.97)}
.kpi.on{border-color:var(--y);box-shadow:0 0 0 1px var(--y) inset}
.bar{position:sticky;top:0;z-index:10;background:rgba(11,13,18,.94);backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);
  border-bottom:1px solid var(--line);padding:10px 0 8px}
.chips{display:flex;gap:6px;overflow-x:auto;padding:0 16px 6px;scrollbar-width:none}.chips::-webkit-scrollbar{display:none}
.f{flex:none;border:1px solid var(--line);background:var(--card);color:#c9d3ea;border-radius:999px;padding:7px 13px;font-size:14px;font-weight:600}
.f.on{background:var(--y);color:#111;border-color:var(--y)}
.f small{opacity:.7;font-weight:500;margin-left:3px}
.search{margin:2px 16px 0;display:flex;gap:8px}
.search input{flex:1;background:#0f1218;border:1px solid var(--line);color:var(--t);border-radius:12px;padding:9px 12px;font-size:16px}
.search button{background:#232a36;color:#c9d3ea;border:0;border-radius:12px;padding:0 12px;font-size:14px}
.chip.new{background:#2b1f4d;color:#cbb6ff}
.chip.deal{background:#0f3b44;color:#5fe3f5}
.hide{display:none!important}
.noresults{display:none;color:var(--m);text-align:center;padding:24px;border:1px dashed var(--line);border-radius:16px;margin-top:10px}
"""

FILTER_JS = r"""
<script>
(function(){
  // Siempre abre en "Disponibles" (no se recuerda el filtro anterior, para que nunca se vea vacía al entrar).
  var st={v:'av',c:'all',s:'all',q:''};
  try{localStorage.removeItem('prf');}catch(e){}
  var $=function(q){return Array.prototype.slice.call(document.querySelectorAll(q));};
  function apply(){
    var shown=0;
    $('.item').forEach(function(it){
      if(it.classList.contains('ref')){it.classList.toggle('hide',st.s!=='all'&&it.dataset.store!==st.s);return;}  // revendedores: siempre visibles
      var d=it.dataset, ok=true;
      if(st.v==='av') ok=d.avail==='av'||d.avail==='pre';
      else if(st.v==='new') ok=d.new==='1';
      else if(st.v==='pre') ok=d.avail==='pre';
      else if(st.v==='out') ok=d.avail==='out'||d.avail==='unk';
      if(ok&&st.c!=='all') ok=d.cat===st.c;
      if(ok&&st.s!=='all') ok=d.store===st.s;
      if(ok&&st.q) ok=d.q.indexOf(st.q)>=0;
      it.classList.toggle('hide',!ok); if(ok) shown++;
    });
    $('.store').forEach(function(box){
      if(box.classList.contains('refbox')){var m=st.s==='all'||box.dataset.store===st.s;box.classList.toggle('hide',!m);if(m&&st.s!=='all')box.open=true;return;}
      var vis=box.querySelectorAll('.item:not(.hide)').length, any=box.querySelectorAll('.item').length;
      var cnt=box.querySelector('.count'); if(cnt&&cnt.dataset.fixed!=='1'){cnt.textContent=vis;cnt.classList.toggle('zero',!vis);}
      var filtering=st.v!=='av'||st.c!=='all'||st.q||st.s!=='all';
      var storeMatch=st.s==='all'||box.dataset.store===st.s;
      box.classList.toggle('hide', !storeMatch || (filtering && !vis && (st.s==='all')));
      $('.empty',box).forEach(function(e){e.classList.toggle('hide', filtering && st.v!=='av');});
      if(vis) box.open=true;
    });
    document.querySelector('.noresults').style.display=shown?'none':'block';
    $('[data-v]').forEach(function(b){b.classList.toggle('on',b.dataset.v===st.v);});
    $('[data-c]').forEach(function(b){b.classList.toggle('on',b.dataset.c===st.c);});
    $('[data-s]').forEach(function(b){b.classList.toggle('on',b.dataset.s===st.s);});
  }
  document.addEventListener('click',function(e){
    var b=e.target.closest('[data-v],[data-c],[data-s]'); if(!b) return;
    if(b.dataset.v) st.v=b.dataset.v; if(b.dataset.c) st.c=b.dataset.c; if(b.dataset.s) st.s=b.dataset.s;
    apply(); if(b.classList.contains('kpi')) document.querySelector('.bar').scrollIntoView({behavior:'smooth'});
  });
  var inp=document.getElementById('q');
  inp.addEventListener('input',function(){st.q=inp.value.trim().toLowerCase();apply();});
  function reset(){st={v:'av',c:'all',s:'all',q:''};inp.value='';apply();}
  document.getElementById('reset').addEventListener('click',reset);
  document.getElementById('clear2').addEventListener('click',reset);
  apply();
})();
</script>"""


def current_deals(conn, settings) -> list[dict]:
    """Publicaciones de revendedores disponibles con precio dentro del margen sobre el retail de referencia."""
    margin = float(settings.raw.get("reseller_deal_margin_pct", 10))
    defaults = settings.raw.get("retail_reference_mxn") or {}
    rows = conn.execute("""
        SELECT l.*, p.category, p.priority, s.name store_name, s.code store_code,
          (SELECT MIN(x.price) FROM listings x WHERE x.product_id=l.product_id AND x.price IS NOT NULL
             AND x.seller_type IN ('first_party','official_store')) ref_direct
        FROM listings l JOIN products p ON p.id=l.product_id JOIN stores s ON s.id=l.store_id
        WHERE l.seller_type='reseller' AND l.availability IN ('available','preorder') AND l.price IS NOT NULL
          AND p.priority IN ('P0','P1','P2')""").fetchall()
    from .classify import is_asian_edition, is_pokemon_tcg
    out = []
    for r in rows:
        if not is_pokemon_tcg(r["title"]) or is_asian_edition(r["title"]):
            continue
        ref = r["ref_direct"] or defaults.get(r["category"])
        if ref and ref * 0.5 <= r["price"] <= ref * (1 + margin / 100):
            d = dict(r); d["ref"] = float(ref); d["pct"] = (r["price"] - ref) / ref * 100
            out.append(d)
    return sorted(out, key=lambda d: d["pct"])


def _deals_section(conn, settings) -> str:
    deals = current_deals(conn, settings)
    resellers = [c.get("name") for c in settings.stores.values() if c.get("reseller") and c.get("enabled")]
    head = (f'<h2>💎 Revendedores (solo referencia)</h2><div class="note">Vigilando: {esc(", ".join(resellers))}. '
            f'Aquí ves los que están cerca del retail (hasta {settings.raw.get("reseller_deal_margin_pct", 10)}% arriba). '
            f'Por Telegram solo te aviso si hay un descuento fuerte.</div>')
    wanted_html = _wanted_resellers_section(conn, settings)
    if not deals:
        return (head + '<div class="store refbox"><div class="empty">Ahorita ningún revendedor está cerca del precio retail.</div></div>'
                + wanted_html)
    items = []
    for d in deals:
        img = f'<img src="{esc(d["image_url"])}" alt="" loading="lazy">' if d["image_url"] else '<div class="noimg">💎</div>'
        vs = f'{abs(d["pct"]):.0f}% {"abajo" if d["pct"] < 0 else "arriba"} del retail' if abs(d["pct"]) >= 1 else "= retail"
        items.append(f'<a class="item deal ref" href="{esc(d["url"])}" target="_blank" rel="noopener">{img}<div class="info">'
                     f'<div class="title">{esc(d["title"])}</div><div class="meta"><span class="price">{money(d["price"])}</span>'
                     f'<span class="chip deal">{esc(vs)}</span><span class="chip">{esc(d["store_name"])}</span>'
                     f'<span class="chip">retail {money(d["ref"])}</span></div></div><span class="go">›</span></a>')
    return head + '<div class="store refbox">' + "".join(items) + "</div>" + wanted_html


def _reseller_stores_section(conn, settings, resellers) -> str:
    """Una caja por revendedor (Mexplay, Colecciona, Kanto Cards…) con sus cajas grandes disponibles. Solo referencia."""
    from .classify import is_asian_edition, is_pokemon_tcg
    if not resellers:
        return ""
    defaults = settings.raw.get("retail_reference_mxn") or {}
    out = ['<h2>💎 Revendedores — solo referencia de precio</h2><div class="note">No es venta directa. '
           'Te aviso por Telegram solo si alguno tiene un buen descuento.</div>']
    for st in sorted(resellers, key=lambda r: r["name"]):
        rows = conn.execute("""
            SELECT l.*, p.category FROM listings l JOIN products p ON p.id=l.product_id
            WHERE l.store_id=? AND l.availability IN ('available','preorder') AND l.price IS NOT NULL
              AND p.priority IN ('P0','P1','P2') ORDER BY l.price""", (st["id"],)).fetchall()
        rows = [r for r in rows if is_pokemon_tcg(r["title"]) and not is_asian_edition(r["title"])]
        code = esc(st["code"])
        out.append(f'<details class="store refbox" data-store="{code}"><summary><span>💎 {esc(st["name"])}</span>'
                   f'<span class="count" data-fixed="1">{len(rows)}</span></summary>')
        if not rows:
            out.append('<div class="empty">Sin cajas grandes disponibles ahorita.</div>')
        for d in rows:
            img = f'<img src="{esc(d["image_url"])}" alt="" loading="lazy">' if d["image_url"] else '<div class="noimg">💎</div>'
            ref = defaults.get(d["category"])
            vs = ""
            if ref:
                pct = (d["price"] - ref) / ref * 100
                vs = f'<span class="chip">{abs(pct):.0f}% {"abajo" if pct < 0 else "arriba"} del retail</span>'
            out.append(f'<a class="item ref" data-store="{code}" href="{esc(d["url"])}" target="_blank" rel="noopener">{img}'
                       f'<div class="info"><div class="title">{esc(d["title"])}</div><div class="meta">'
                       f'<span class="price">{money(d["price"])}</span>{vs}</div></div><span class="go">›</span></a>')
        out.append("</details>")
    return "".join(out)


def wanted_reseller_listings(conn, settings) -> list[tuple[str, list[dict]]]:
    """Tus productos de LOS QUIERO (config/wanted.yaml) en revendedores, a cualquier precio: solo referencia."""
    from .classify import is_asian_edition
    from .fastlane import load_wanted, match_wanted
    try:
        wanted = load_wanted()
    except Exception:
        return []
    defaults = settings.raw.get("retail_reference_mxn") or {}
    rows = conn.execute("""
        SELECT l.*, p.category, s.name store_name,
          (SELECT MIN(x.price) FROM listings x WHERE x.product_id=l.product_id AND x.price IS NOT NULL
             AND x.seller_type IN ('first_party','official_store')) ref_direct
        FROM listings l JOIN products p ON p.id=l.product_id JOIN stores s ON s.id=l.store_id
        WHERE l.seller_type='reseller' AND l.availability!='removed' AND l.price IS NOT NULL""").fetchall()
    groups: dict[str, list[dict]] = {}
    for r in rows:
        if is_asian_edition(r["title"]):
            continue
        w = match_wanted(wanted, r["title"])
        if not w:
            continue
        d = dict(r)
        ref = r["ref_direct"] or defaults.get(r["category"])
        d["ref"] = float(ref) if ref else None
        groups.setdefault(w.id, []).append(d)
    order = {w.id: (i, w.name) for i, w in enumerate(wanted)}
    out = []
    for wid in sorted(groups, key=lambda k: order[k][0]):
        items = sorted(groups[wid], key=lambda d: (d["availability"] not in ("available", "preorder"), d["price"]))
        out.append((order[wid][1], items))
    return out


def _wanted_resellers_section(conn, settings) -> str:
    groups = wanted_reseller_listings(conn, settings)
    head = ('<h2>🎯 LOS QUIERO en revendedores (referencia)</h2><div class="note">Precios de tus productos en '
            'revendedores, aunque estén caros. No es venta directa.</div>')
    if not groups:
        return head + '<div class="store refbox"><div class="empty">Ningún revendedor tiene ahorita tus productos.</div></div>'
    parts = [head]
    for name, items in groups:
        rows = []
        for d in items:
            img = f'<img src="{esc(d["image_url"])}" alt="" loading="lazy">' if d["image_url"] else '<div class="noimg">💎</div>'
            hay = d["availability"] in ("available", "preorder")
            estado = ("Preventa" if d["availability"] == "preorder" else "Disponible") if hay else "Agotado"
            vs = ""
            if d["ref"]:
                pct = (d["price"] - d["ref"]) / d["ref"] * 100
                vs = f'<span class="chip">{abs(pct):.0f}% {"abajo" if pct < 0 else "arriba"} del retail</span>' \
                    if abs(pct) >= 1 else '<span class="chip">= retail</span>'
            rows.append(f'<a class="item ref" href="{esc(d["url"])}" target="_blank" rel="noopener"{"" if hay else " style=opacity:.55"}>'
                        f'{img}<div class="info"><div class="title">{esc(d["title"])}</div><div class="meta">'
                        f'<span class="price">{money(d["price"])}</span><span class="chip">{esc(d["store_name"])}</span>'
                        f'<span class="chip">{estado}</span>{vs}</div></div><span class="go">›</span></a>')
        parts.append(f'<div class="store refbox"><div style="padding:12px 16px 4px;font-weight:700">{esc(name)}</div>{"".join(rows)}</div>')
    return "".join(parts)


def render_site(conn, settings) -> str:
    now = datetime.now(MX).strftime("%d/%m/%Y %H:%M")
    stores = conn.execute("SELECT * FROM stores ORDER BY name").fetchall()
    rows = conn.execute("""
        SELECT l.*, p.priority, p.category FROM listings l JOIN products p ON p.id=l.product_id
        WHERE l.seller_type IN ('first_party','official_store') AND l.availability!='removed'
        ORDER BY CASE l.availability WHEN 'available' THEN 0 WHEN 'preorder' THEN 1 ELSE 2 END, p.priority, l.price
    """).fetchall()
    # Productos chicos (P3) solo se muestran en tiendas marcadas para "avisar de todo" (Liverpool, Walmart).
    show_all = {r["id"] for r in stores if settings.stores.get(r["code"], {}).get("alert_min_priority") == "P3"}
    rows = [r for r in rows if r["priority"] != "P3" or r["store_id"] in show_all]
    # "Novedades": productos con alerta (nuevo, restock, preventa, baja de precio) en las últimas 24 h.
    new_ids = {r[0] for r in conn.execute(
        "SELECT DISTINCT listing_id FROM alerts WHERE listing_id IS NOT NULL AND alert_type IN "
        "('RESTOCK','NEW_LISTING','PREORDER','PREORDER_TO_AVAILABLE','PRICE_DROP','TARGET_PRICE') "
        "AND datetime(timestamp)>=datetime('now','-1 day')")}
    # Si una tienda no se ha podido revisar en un rato, sus "disponibles" ya no se dan por buenos.
    from datetime import timedelta, timezone
    now_utc = datetime.now(timezone.utc)
    interval = {s["id"]: int(settings.stores.get(s["code"], {}).get("interval_seconds", 600)) for s in stores}
    fixed = []
    for r in rows:
        d = dict(r)
        try:
            age = (now_utc - datetime.fromisoformat(d["last_checked"])).total_seconds()
        except (TypeError, ValueError):
            age = 0
        if d["availability"] in ("available", "preorder") and age > max(3 * interval.get(d["store_id"], 600), 3600):
            d["availability"] = "unknown"
        fixed.append(d)
    rows = fixed
    new_ids = {i for i in new_ids if any(r["id"] == i and r["availability"] in ("available", "preorder") for r in rows)}
    by_store: dict[int, list] = {}
    for r in rows:
        by_store.setdefault(r["store_id"], []).append(r)
    buyable = [r for r in rows if r["availability"] in ("available", "preorder")]
    n_new = sum(1 for r in rows if r["id"] in new_ids)
    n_pre = sum(1 for r in rows if r["availability"] == "preorder")
    n_out = sum(1 for r in rows if r["availability"] not in ("available", "preorder"))  # agotados o sin confirmar
    shops = [s for s in stores if s["source_type"] != "official_news" and not settings.stores.get(s["code"], {}).get("reseller")]
    watching = sum(1 for s in shops if s["monitoring_status"] != "disabled")
    code_of = {s["id"]: s["code"] for s in stores}

    def order(s):
        featured = settings.stores.get(s["code"], {}).get("featured")
        n = sum(1 for r in by_store.get(s["id"], []) if r["availability"] in ("available", "preorder"))
        return (featured or 99, -n, s["monitoring_status"] == "disabled", s["name"])
    shops = sorted(shops, key=order)

    def cat_count(c):
        return sum(1 for r in buyable if CAT_GROUP.get(r["category"], "otro") == c)
    store_chips = "".join(
        f'<button class="f" data-s="{esc(s["code"])}">{"⭐ " if settings.stores.get(s["code"], {}).get("featured") else ""}'
        f'{esc(s["name"].split(" —")[0])}</button>' for s in shops if s["monitoring_status"] != "disabled")
    resellers = [s for s in stores if settings.stores.get(s["code"], {}).get("reseller")
                 and settings.stores.get(s["code"], {}).get("enabled")]
    store_chips += "".join(f'<button class="f" data-s="{esc(s["code"])}">💎 {esc(s["name"])}</button>' for s in resellers)

    parts = [f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="theme-color" content="#0b0d12">
<meta http-equiv="refresh" content="600"><title>PokéRadar MX</title><style>{PAGE_CSS}{FILTER_CSS}</style></head><body>
<header><h1>Poké<b>Radar</b> MX</h1>
<div class="sub">Solo venta directa de cada tienda · cajas grandes, ETB y ediciones especiales</div>
<div class="upd">Actualizado: {now} (hora CDMX) · se revisa cada ~10 min</div></header>
<div class="kpis"><button class="kpi" data-v="av"><b>{len(buyable)}</b><span>disponibles ahora</span></button>
<button class="kpi" data-v="new"><b>{n_new}</b><span>novedades 24 h</span></button>
<button class="kpi" data-v="out"><b>{n_out}</b><span>agotados vigilados</span></button></div>
<nav class="bar">
 <div class="chips"><button class="f" data-v="av">Disponibles<small>{len(buyable)}</small></button>
  <button class="f" data-v="new">🆕 Novedades<small>{n_new}</small></button>
  <button class="f" data-v="pre">📅 Preventa<small>{n_pre}</small></button>
  <button class="f" data-v="out">Agotados<small>{n_out}</small></button>
  <button class="f" data-v="all">Todo</button></div>
 <div class="chips"><button class="f" data-c="all">Todas las cajas</button>
  <button class="f" data-c="etb">Elite Trainer Box<small>{cat_count('etb')}</small></button>
  <button class="f" data-c="bundle">Booster Bundle<small>{cat_count('bundle')}</small></button>
  <button class="f" data-c="box">Booster Box<small>{cat_count('box')}</small></button>
  <button class="f" data-c="upc">Ultra Premium<small>{cat_count('upc')}</small></button>
  <button class="f" data-c="coleccion">Colecciones<small>{cat_count('coleccion')}</small></button>
  <button class="f" data-c="otro">Otros</button></div>
 <div class="chips"><button class="f" data-s="all">Todas las tiendas</button>{store_chips}</div>
 <div class="search"><input id="q" type="search" placeholder="Buscar (ej. Pitch Black, Charizard, 151)…" autocomplete="off">
  <button id="reset">Limpiar</button></div>
</nav><main>
<div class="noresults">No hay productos con ese filtro ahorita. Te aviso por Telegram en cuanto aparezcan.<br><br>
<button class="f on" id="clear2">Ver todo lo disponible</button></div>
<h2>¿Dónde hay? — por tienda</h2>"""]
    for s in shops:
        items = by_store.get(s["id"], [])
        n_av = sum(1 for r in items if r["availability"] in ("available", "preorder"))
        disabled = s["monitoring_status"] == "disabled"
        status = {"ok": "", "error": " · ⚠️ sin respuesta", "blocked": " · ⛔ bloqueada", "pending": " · iniciando"}.get(
            s["monitoring_status"], "")
        star = "⭐ " if settings.stores.get(s["code"], {}).get("featured") else ""
        parts.append(f'<details class="store{" fav" if star else ""}" data-store="{esc(s["code"])}" {"open" if n_av or star else ""}>'
                     f'<summary><span>{star}{esc(s["name"].split(" —")[0])}<span class="note">{esc(status)}</span></span>'
                     f'<span class="count {"zero" if not n_av else ""}" data-fixed="{1 if disabled else 0}">'
                     f'{n_av if not disabled else "—"}</span></summary>')
        if disabled:
            links = settings.stores.get(s["code"], {}).get("quick_links", [])
            why = {"amazon": "Se vigila con Keepa (solo vendido por Amazon).",
                   "palacio": "Su sitio bloquea revisiones automáticas (Cloudflare).",
                   "sams": "Sam's prohíbe revisar su buscador y pide verificar identidad a los robots."}.get(s["code"], "Revisión manual.")
            link = f' <a href="{esc(links[0])}" target="_blank" rel="noopener" style="color:var(--y)">Abrir tienda ›</a>' if links else ""
            parts.append(f'<div class="empty">{esc(why)}{link}</div>')
        elif not n_av:
            parts.append('<div class="empty">Nada en venta directa ahora mismo. Te aviso en cuanto llegue.</div>')
        parts += [_item_html(r, r["id"] in new_ids, code_of[s["id"]]) for r in items]
        parts.append("</details>")

    parts.append(_reseller_stores_section(conn, settings, resellers))
    parts.append(_deals_section(conn, settings))
    ann = conn.execute("SELECT * FROM official_announcements ORDER BY COALESCE(release_date, announcement_date) DESC LIMIT 6").fetchall()
    if ann:
        parts.append('<h2>Anuncios oficiales de Pokémon</h2><div class="card-list">')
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
    parts.append('<footer>PokéRadar MX · solo detecta y avisa, nunca compra.<br>Revendedores: solo como referencia de precio.</footer></main>')
    parts.append(FILTER_JS + "</body></html>")
    return "".join(parts)
