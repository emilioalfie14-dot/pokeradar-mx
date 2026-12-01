"""Carga de configuración: config/sources.yaml + variables de entorno (.env)."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


@dataclass
class Settings:
    raw: dict
    db_path: Path
    telegram_token: str | None = None
    telegram_chat_id: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    email_to: str | None = None
    contact_email: str = "sin-contacto"
    dashboard_token: str | None = None
    public_base_url: str = "http://localhost:8000"
    site_url: str | None = None
    ml_client_id: str | None = None
    ml_client_secret: str | None = None
    ml_redirect_uri: str | None = None
    stores: dict = field(default_factory=dict)

    @property
    def allowed_domains(self) -> list[str]:
        return self.raw.get("allowed_domains", [])

    @property
    def engine(self) -> dict:
        return self.raw.get("engine", {})

    @property
    def user_agent(self) -> str:
        return self.raw.get("user_agent", "PokeRadarMX/0.1").format(contact_email=self.contact_email)


def _clean_token(tok: str | None) -> str | None:
    """Tolera errores comunes al pegar el token: espacios, saltos de línea, comillas o el prefijo 'bot'."""
    if not tok:
        return None
    tok = re.sub(r"\s|[\"'`]", "", tok)
    m = re.search(r"\d{6,}:[A-Za-z0-9_-]{30,}", tok)
    return m.group(0) if m else tok


def load_settings(config_path: str | Path | None = None, db_path: str | Path | None = None) -> Settings:
    config_path = Path(config_path or os.getenv("POKERADAR_CONFIG", ROOT / "config" / "sources.yaml"))
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    return Settings(
        raw=raw,
        db_path=Path(db_path or os.getenv("POKERADAR_DB", ROOT / "data" / "pokeradar.db")),
        telegram_token=_clean_token(os.getenv("TELEGRAM_BOT_TOKEN")),
        telegram_chat_id=re.sub(r"[^\d-]", "", os.getenv("TELEGRAM_CHAT_ID") or "") or None,
        smtp_host=os.getenv("SMTP_HOST") or None,
        smtp_port=int(os.getenv("SMTP_PORT", "587")),
        smtp_user=os.getenv("SMTP_USER") or None,
        smtp_password=os.getenv("SMTP_PASSWORD") or None,
        email_to=os.getenv("ALERT_EMAIL_TO") or None,
        contact_email=os.getenv("CONTACT_EMAIL", "sin-contacto"),
        dashboard_token=os.getenv("DASHBOARD_TOKEN") or None,
        public_base_url=os.getenv("PUBLIC_BASE_URL", "http://localhost:8000"),
        site_url=os.getenv("SITE_URL") or None,
        ml_client_id=os.getenv("ML_CLIENT_ID") or None,
        ml_client_secret=os.getenv("ML_CLIENT_SECRET") or None,
        ml_redirect_uri=os.getenv("ML_REDIRECT_URI") or None,
        stores=raw.get("stores", {}),
    )
