"""Réglages lus dans l'environnement (variables préfixées RODLESANS_)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

FEED_URL = (
    "https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/"
    "prix-des-carburants-en-france-flux-instantane-v2/exports/json"
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RODLESANS_")

    database_url: str = "postgresql://rodlesans:rodlesans@localhost:5432/rodlesans"
    valhalla_url: str = "http://localhost:8002"
    feed_url: str = FEED_URL
    valhalla_timeout_s: float = 2.0
    # Temps total accordé à Valhalla par requête ; au-delà, on finit à vol d'oiseau.
    valhalla_budget_s: float = 2.5


@lru_cache
def get_settings() -> Settings:
    return Settings()
