"""Mercado Libre México — API oficial (api.mercadolibre.com) con OAuth.

Realidad verificada (2025-2026): todas las llamadas requieren access token, y varios integradores reportan
que la búsqueda pública /sites/MLM/search dejó de estar disponible para apps comunes. Por eso:
  1) Se intenta la búsqueda oficial con tu token.
  2) Si responde 403, se usa el modo "lista de vigilancia": publicaciones (MLM...) o productos de catálogo
     (/p/MLM...) que agregues desde el dashboard; se consultan con /items y /products/{id}/items.
"""
from __future__ import annotations

import os
import re
import time

from ..http import SourceBlocked
from ..models import AVAILABLE, OUT_OF_STOCK, MonitorResult, Observation
from .base import Monitor

API = "https://api.mercadolibre.com"
TOKEN_KEY = "ml_token"


def authorize_url(client_id: str, redirect_uri: str) -> str:
    return (f"https://auth.mercadolibre.com.mx/authorization?response_type=code&client_id={client_id}"
            f"&redirect_uri={redirect_uri}")


def exchange_code(client, settings, code: str) -> dict:
    r = client.post(f"{API}/oauth/token", data={
        "grant_type": "authorization_code", "client_id": settings.ml_client_id,
        "client_secret": settings.ml_client_secret, "code": code, "redirect_uri": settings.ml_redirect_uri})
    r.raise_for_status()
    tok = r.json()
    tok["expires_at"] = time.time() + int(tok.get("expires_in", 21600)) - 300
    return tok


def item_id_from_url(url: str) -> str | None:
    m = re.search(r"(MLM)-?(\d+)", url)
    return m.group(1) + m.group(2) if m else None


class MercadoLibreMonitor(Monitor):
    method = "mercadolibre_api"

    def _token(self) -> str:
        tok = self.ctx.kv_get(TOKEN_KEY)
        if not tok and os.getenv("ML_REFRESH_TOKEN"):
            tok = {"refresh_token": os.getenv("ML_REFRESH_TOKEN"), "expires_at": 0}   # p. ej. en GitHub Actions
        if not tok:
            raise RuntimeError("Falta autorizar Mercado Libre: ejecuta `python -m pokeradar ml-auth`.")
        if time.time() >= tok.get("expires_at", 0):
            s = self.ctx.settings
            r = self.client.post(f"{API}/oauth/token", data={
                "grant_type": "refresh_token", "client_id": s.ml_client_id, "client_secret": s.ml_client_secret,
                "refresh_token": tok["refresh_token"]})
            r.raise_for_status()
            new = r.json()
            new["expires_at"] = time.time() + int(new.get("expires_in", 21600)) - 300
            self.ctx.kv_set(TOKEN_KEY, new)
            tok = new
        return tok["access_token"]

    def _get(self, path: str, params: dict | None = None):
        r = self.client.get(f"{API}{path}", params=params, check_robots=False,
                            headers={"Authorization": f"Bearer {self._token()}"})
        r.raise_for_status()
        return r.json()

    def official_ids(self) -> set[str]:
        """Tiendas oficiales permitidas (config + las fijadas con `python -m pokeradar ml-store URL`)."""
        ids = {str(x) for x in self.cfg.get("official_store_ids", [])}
        ids |= {str(x) for x in self.ctx.kv_get("ml_official_store_ids", [])}
        return ids

    def discover_official_stores(self) -> None:
        """Lista las tiendas oficiales que venden 'pokemon tcg' para elegir la correcta."""
        try:
            data = self._get("/sites/MLM/search", {"q": "pokemon tcg", "limit": 50})
        except Exception as exc:
            self.ctx.log(f"[mercadolibre] no pude listar tiendas oficiales: {exc}")
            return
        found = {}
        for x in data.get("results", []):
            if x.get("official_store_id"):
                found.setdefault(x["official_store_id"], (x.get("official_store_name") or "", x.get("title", "")))
        self.ctx.log("[mercadolibre] tiendas oficiales con Pokémon TCG: " +
                     ("; ".join(f"{k} = {v[0]} (ej. {v[1][:50]})" for k, v in found.items()) or "ninguna"))

    def run(self) -> MonitorResult:
        res = MonitorResult(complete=False)
        item_ids: list[str] = []
        allowed = self.official_ids()
        if self.cfg.get("only_official_store", True) and not allowed:
            self.discover_official_stores()
            raise RuntimeError("Falta fijar la tienda oficial de Pokémon (revisa el log de tiendas encontradas "
                               "o corre el workflow con ml_store_url)")
        search_ok = self.ctx.kv_get("ml_search_ok", True)
        if search_ok:
            try:
                for kw in self.ctx.keywords():
                    for osid in (allowed or [None]):
                        params = {"q": kw, "limit": 50}
                        if osid:
                            params["official_store_id"] = osid
                        data = self._get("/sites/MLM/search", params)
                        item_ids += [x["id"] for x in data.get("results", [])]
            except SourceBlocked:
                self.ctx.log("[mercadolibre] /sites/MLM/search no permitido para esta app; usando lista de vigilancia.")
                self.ctx.kv_set("ml_search_ok", False)
        # lista de vigilancia
        for url in self.ctx.watch_urls(self.code):
            m = re.search(r"/p/(MLM\d+)", url)
            if m:
                try:
                    data = self._get(f"/products/{m.group(1)}/items")
                    item_ids += [x["item_id"] for x in data.get("results", [])]
                except Exception as exc:
                    self.ctx.log(f"[mercadolibre] catálogo {m.group(1)}: {exc}")
                continue
            m = re.search(r"(MLM)-?(\d+)", url)
            if m:
                item_ids.append(m.group(1) + m.group(2))
        item_ids = list(dict.fromkeys(item_ids))
        sellers: dict[int, dict] = {}
        for i in range(0, len(item_ids), 20):
            batch = self._get("/items", {"ids": ",".join(item_ids[i:i + 20])})
            for entry in batch:
                if entry.get("code") != 200:
                    continue
                it = entry["body"]
                sid = it.get("seller_id")
                if sid and sid not in sellers:
                    sellers[sid] = self._seller(sid)
                if self.cfg.get("only_official_store", True) and str(it.get("official_store_id")) not in allowed:
                    continue      # revendedores y tiendas oficiales de otras marcas: fuera
                res.observations.append(self.to_obs(it, sellers.get(sid, {})))
        return res

    def _seller(self, sid: int) -> dict:
        try:
            u = self._get(f"/users/{sid}")
        except Exception:
            return {}
        rep = u.get("seller_reputation") or {}
        return {"nickname": u.get("nickname"), "power_seller_status": rep.get("power_seller_status"),
                "transactions_completed": (rep.get("transactions") or {}).get("completed", 0),
                "level_id": rep.get("level_id")}

    def to_obs(self, it: dict, seller: dict) -> Observation:
        verified = {str(x) for x in self.cfg.get("verified_brand_official_store_ids", [])}
        osid = it.get("official_store_id")
        rep = dict(seller)
        rep["brand_official"] = bool(osid) and (str(osid) in verified or str(osid) in self.official_ids())
        avail = AVAILABLE if it.get("status") == "active" and (it.get("available_quantity") or 0) > 0 else OUT_OF_STOCK
        ship = it.get("shipping") or {}
        gtin = next((a.get("value_name") for a in it.get("attributes", []) if a.get("id") == "GTIN"), None)
        return Observation(
            store_code=self.code, external_id=it["id"], url=it.get("permalink", ""), title=it.get("title", ""),
            availability=avail, price=it.get("price"), currency=it.get("currency_id", "MXN"),
            shipping_cost=0.0 if ship.get("free_shipping") else None,
            seller=seller.get("nickname") or str(it.get("seller_id")),
            seller_type="official_store" if osid else "marketplace_seller", seller_reputation=rep,
            image_url=it.get("thumbnail"), gtin=gtin)
