"""Dashboard web responsive (iPhone y computadora). Se puede 'Agregar a pantalla de inicio' en Safari."""
from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from ..db import connect, now_iso, sync_stores
from ..http import domain_allowed
from ..settings import load_settings

HERE = Path(__file__).parent
settings = load_settings()
conn = connect(settings.db_path)
sync_stores(conn, settings.stores)

app = FastAPI(title="PokéRadar MX")
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")

AVAIL_ES = {"available": "Disponible", "out_of_stock": "Agotado", "preorder": "Preventa",
            "coming_soon": "Próximamente", "removed": "Retirado", "unknown": "Sin dato"}
templates.env.filters["avail"] = lambda v: AVAIL_ES.get(v, v)
from ..present import strip_tags  # noqa: E402
templates.env.filters["plain"] = strip_tags
templates.env.filters["money"] = lambda v: "—" if v is None else f"${v:,.0f}"


def auth(request: Request):
    tok = settings.dashboard_token
    if not tok:
        return
    given = request.query_params.get("token") or request.cookies.get("pr_token")
    if given != tok:
        raise HTTPException(401, "Token inválido. Abre el dashboard con ?token=TU_TOKEN")


def q(sql: str, *args):
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


@app.get("/", response_class=HTMLResponse)
def index(request: Request, _=Depends(auth), store: str | None = None, prio: str | None = None,
          avail: str | None = None, search: str | None = None):
    where, args = ["1=1"], []
    if store:
        where.append("s.code=?"); args.append(store)
    if prio:
        where.append("p.priority=?"); args.append(prio)
    if avail:
        where.append("l.availability=?"); args.append(avail)
    if search:
        where.append("(p.name LIKE ? OR l.title LIKE ?)"); args += [f"%{search}%", f"%{search}%"]
    listings = q(f"""SELECT l.*, p.name pname, p.priority, p.id pid, p.target_price, s.name store_name, s.code store_code
                     FROM listings l JOIN products p ON p.id=l.product_id JOIN stores s ON s.id=l.store_id
                     WHERE {' AND '.join(where)}
                     ORDER BY CASE l.availability WHEN 'available' THEN 0 WHEN 'preorder' THEN 1 ELSE 2 END,
                              p.priority, l.last_changed DESC LIMIT 300""", *args)
    compare = q("""SELECT p.id, p.name, p.priority, p.target_price, COUNT(l.id) n,
                          MIN(l.price) min_p, MAX(l.price) max_p, AVG(l.price) avg_p,
                          SUM(l.availability IN ('available','preorder')) buyable
                   FROM products p JOIN listings l ON l.product_id=p.id
                   WHERE l.price IS NOT NULL AND l.availability!='removed'
                   GROUP BY p.id HAVING n>=1 ORDER BY p.priority, buyable DESC, n DESC LIMIT 100""")
    resp = templates.TemplateResponse(request, "index.html", {
        "alerts": q("SELECT a.*, s.name store_name FROM alerts a LEFT JOIN stores s ON s.id=a.store_id "
                    "WHERE alert_type NOT IN ('REPORT','TEST') ORDER BY a.id DESC LIMIT 40"),
        "stores": q("""SELECT s.*, (SELECT COUNT(*) FROM listings l WHERE l.store_id=s.id) n,
                       (SELECT COUNT(*) FROM listings l WHERE l.store_id=s.id AND l.availability IN ('available','preorder')) n_av
                       FROM stores s ORDER BY s.source_type='official_news' DESC, s.name"""),
        "announcements": q("SELECT * FROM official_announcements ORDER BY COALESCE(release_date, announcement_date) DESC LIMIT 40"),
        "upcoming": q("SELECT * FROM products WHERE status='announced' ORDER BY official_release_date"),
        "listings": listings, "compare": compare,
        "quick_links": {c: cfg.get("quick_links", []) for c, cfg in settings.stores.items() if cfg.get("quick_links")},
        "store_names": {c: cfg["name"] for c, cfg in settings.stores.items()},
        "f": {"store": store, "prio": prio, "avail": avail, "search": search},
        "kpi": {
            "available_p0p1": conn.execute("SELECT COUNT(*) FROM listings l JOIN products p ON p.id=l.product_id "
                                            "WHERE l.availability IN ('available','preorder') AND p.priority IN ('P0','P1')").fetchone()[0],
            "restocks_24h": conn.execute("SELECT COUNT(*) FROM alerts WHERE alert_type='RESTOCK' "
                                         "AND datetime(timestamp)>=datetime('now','-1 day')").fetchone()[0],
            "new_24h": conn.execute("SELECT COUNT(*) FROM alerts WHERE alert_type IN ('NEW_LISTING','PREORDER') "
                                    "AND datetime(timestamp)>=datetime('now','-1 day')").fetchone()[0],
            "products": conn.execute("SELECT COUNT(*) FROM products").fetchone()[0],
        },
    })
    if settings.dashboard_token and request.query_params.get("token"):
        resp.set_cookie("pr_token", settings.dashboard_token, httponly=True, samesite="lax", max_age=3600 * 24 * 90)
    return resp


@app.post("/watch")
def add_watch(url: str = Form(...), _=Depends(auth)):
    url = url.strip()
    if not domain_allowed(url, settings.allowed_domains):
        raise HTTPException(400, "Solo se aceptan URLs HTTPS de dominios oficiales en la lista blanca.")
    from ..__main__ import store_for_url
    code = store_for_url(settings, url)
    if not code:
        raise HTTPException(400, "No reconozco la tienda.")
    sid = conn.execute("SELECT id FROM stores WHERE code=?", (code,)).fetchone()["id"]
    conn.execute("INSERT OR IGNORE INTO watch_urls(store_id,url,origin,created_at) VALUES(?,?,?,?)",
                 (sid, url, "manual", now_iso()))
    return RedirectResponse("/#config", status_code=303)


@app.post("/product/{pid}")
def update_product(pid: int, target_price: str = Form(""), priority: str = Form(""), favorite: str = Form(""),
                   _=Depends(auth)):
    tp = float(target_price) if target_price.strip() else None
    conn.execute("UPDATE products SET target_price=? WHERE id=?", (tp, pid))
    if priority in ("P0", "P1", "P2", "P3"):
        conn.execute("UPDATE products SET priority=? WHERE id=?", (priority, pid))
    conn.execute("UPDATE products SET favorite=? WHERE id=?", (1 if favorite else 0, pid))
    return RedirectResponse("/#comparador", status_code=303)


@app.get("/api/product/{pid}")
def product_detail(pid: int, _=Depends(auth)):
    listings = q("""SELECT l.id, l.url, l.price, l.shipping_cost, l.availability, l.seller, l.seller_grade, l.last_checked,
                    s.name store FROM listings l JOIN stores s ON s.id=l.store_id WHERE l.product_id=? ORDER BY l.price""", pid)
    for l in listings:
        l["prices"] = q("SELECT price, timestamp FROM price_history WHERE listing_id=? ORDER BY timestamp", l["id"])
        l["stock"] = q("SELECT availability, timestamp FROM stock_history WHERE listing_id=? ORDER BY timestamp", l["id"])
    return JSONResponse({"listings": listings})


@app.get("/manifest.json")
def manifest():
    return JSONResponse({"name": "PokéRadar MX", "short_name": "PokéRadar", "start_url": "/", "display": "standalone",
                         "background_color": "#0f1115", "theme_color": "#0f1115",
                         "icons": [{"src": "/static/icon.svg", "sizes": "any", "type": "image/svg+xml"}]})
