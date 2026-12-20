"""Zentrale Settings-Klasse — liest .env genau einmal beim Import."""
from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Statische Konfiguration aus .env.

    Dynamische Werte (SMTP, Branding, Token-TTLs) liegen in der Tabelle
    ``app_settings`` und sind zur Laufzeit per Admin-UI änderbar.
    """

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=False, extra="ignore")

    # Branding (Defaults; Wizard kann sie überschreiben und in app_settings persistieren)
    app_name: str = "HTMLShare"
    app_theme_color: str = "#0d6efd"
    app_language: Literal["de"] = "de"

    # Persistenz
    database_url: str = "postgresql+psycopg://htmlshare:htmlshare@db:5432/htmlshare"

    # Sicherheit
    app_secret: str = Field(..., min_length=16)
    encryption_key: str = Field(..., min_length=32)  # 32-Byte hex == 64 Zeichen
    trusted_proxies: str = "127.0.0.1"

    # Upload-Limits
    max_upload_mb: int = 10
    max_versions: int = 10
    storage_quota_mb: int = 100

    # Struktur-Import (ZIP → virtuelle Ordner + je HTML eine Page).
    # Eigener, höherer Größen-Cap als der Einzel-Upload; harter Deckel auf
    # die Anzahl Seiten pro Import als DoS-/Versehens-Schutz.
    max_import_mb: int = 200
    max_pages_per_import: int = 500

    # Automatische Vorschaubilder (Container `renderer`). Ohne Token bleibt
    # die Funktion aus — die App läuft dann wie zuvor nur mit Titelbildern.
    previews_enabled: bool = True
    renderer_url: str = "http://renderer:8000"
    renderer_token: str = ""

    # Umwandlungsdienst für Videos (Container `transcoder`, ADR 0013). Ohne
    # Token wandelt die App nicht um, auch wenn der Schalter an ist.
    transcoder_url: str = "http://transcoder:8000"
    transcoder_token: str = ""

    # Abrufdienst für die Offline-Kopie von YouTube-Videos (Container
    # `ytfetch`, Profil `youtube-offline`, ADR 0014). Ohne Token gibt es nur
    # die Abspielseite mit Zwei-Klick.
    ytfetch_url: str = "http://ytfetch:8000"
    ytfetch_token: str = ""

    # Logging
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # json im Betrieb (docker-compose.yml), text in Entwicklung und Tests.
    log_format: Literal["json", "text"] = "text"


@lru_cache
def get_settings() -> Settings:
    """Einmaliger Settings-Bezug; FastAPI cached den Aufruf."""
    return Settings()  # type: ignore[call-arg]
