"""Import du flux officiel des prix : téléchargement, lecture, mise en base.

Un import :  python -m rodlesans.feed.ingest
"""

import logging
import sys
from typing import Protocol

import httpx
from pydantic import BaseModel

from rodlesans.feed.parser import parse_record
from rodlesans.models import Station

log = logging.getLogger("rodlesans.ingest")
DOWNLOAD_TIMEOUT_S = 120.0


class IngestReport(BaseModel):
    received: int
    stored: int
    skipped: int


class _Repo(Protocol):
    def upsert(self, stations: list[Station]) -> int: ...
    def record_ingest(self, report: IngestReport) -> None: ...


def ingest(repo: _Repo, client: httpx.Client, feed_url: str) -> IngestReport:
    """Télécharge le flux et l'enregistre.

    Lève une erreur sans rien écrire si le flux est inutilisable.
    """
    response = client.get(feed_url, timeout=DOWNLOAD_TIMEOUT_S)
    response.raise_for_status()
    records = response.json()  # ValueError si ce n'est pas du JSON
    if not isinstance(records, list):
        raise ValueError("flux inattendu : une liste d'enregistrements était attendue")
    if not records:
        raise ValueError("flux vide : aucun enregistrement reçu")

    stations = [s for s in map(parse_record, records) if s is not None]
    stored = repo.upsert(stations)
    report = IngestReport(received=len(records), stored=stored, skipped=len(records) - stored)
    repo.record_ingest(report)
    log.info("import terminé : %s", report.model_dump())
    return report


def main() -> int:
    from rodlesans import db
    from rodlesans.config import get_settings
    from rodlesans.stations_repo import StationsRepo

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    settings = get_settings()
    try:
        with db.connect(settings.database_url) as conn:
            db.migrate(conn)
            with httpx.Client(follow_redirects=True) as client:
                ingest(StationsRepo(conn), client, settings.feed_url)
    except Exception as error:  # noqa: BLE001 - toute panne doit donner le code de sortie 1
        log.error("import échoué : %s: %s", type(error).__name__, error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
