from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TPC_", env_file=".env", extra="ignore")

    app_name: str = "Сравнение цен на запчасти"
    db_url: str = f"sqlite:///{BASE_DIR / 'data' / 'prices.db'}"
    config_path: Path = BASE_DIR / "config" / "sites.yaml"
    cache_dir: Path = BASE_DIR / ".cache" / "http"
    search_cache_ttl: int = 900
    sitemap_cache_ttl: int = 24 * 3600
    request_timeout: float = 20.0
    max_concurrency: int = 18
    min_host_interval: float = 0.25
    markup_percent: int = 10
    user_agent: str = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )


class RegionConfig(BaseModel):
    name: str = "Свердловская область"
    city: str = "Екатеринбург"
    note: str = ""


class SiteConfig(BaseModel):
    key: str
    name: str
    adapter: str
    base_url: str
    region: str = "Россия"
    search_url: str = ""
    enabled: bool = True
    timeout: float = 30.0
    vehicle_type: str = "truck"  # truck | car
    options: dict = Field(default_factory=dict)


class SitesConfig(BaseModel):
    region: RegionConfig = Field(default_factory=RegionConfig)
    sites: list[SiteConfig] = Field(default_factory=list)

    def enabled_sites(self, vehicle_type: str | None = None) -> list[SiteConfig]:
        if vehicle_type is None:
            types: set[str] | None = None
        elif vehicle_type == "salvage":
            types = {"salvage"}
        else:
            types = {vehicle_type, "both"}
        return [s for s in self.sites if s.enabled and (types is None or s.vehicle_type in types)]


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    settings = AppSettings()
    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    (BASE_DIR / "data").mkdir(parents=True, exist_ok=True)
    return settings


@lru_cache(maxsize=1)
def get_sites_config() -> SitesConfig:
    settings = get_settings()
    with open(settings.config_path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    return SitesConfig.model_validate(data)


def reload_config() -> None:
    get_settings.cache_clear()
    get_sites_config.cache_clear()
