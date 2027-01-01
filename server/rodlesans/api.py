"""Routes HTTP de Rod Lésans."""

from collections.abc import Iterator
from datetime import UTC, datetime
from functools import lru_cache
from typing import Annotated, Literal

import httpx
import psycopg
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from rodlesans import db
from rodlesans.config import get_settings
from rodlesans.cost import STALE_AFTER_H
from rodlesans.models import Autonomy, Fuel, LatLon
from rodlesans.opening import is_open_at
from rodlesans.proposals import ProposalRequest, StationProposal, build_proposals
from rodlesans.routing import CrowFlightRouter, FallbackRouter, Router, ValhallaRouter
from rodlesans.stations_repo import StationsRepo

DATA_SOURCE = "Prix des carburants - data.economie.gouv.fr (Licence Ouverte)"
FEED_MAX_AGE_MIN = 60
MAX_RADIUS_KM = 50

app = FastAPI(title="Rod Lésans", version="0.1.0")


# --- Dépendances (remplaçables dans les tests) -----------------------------------


def get_repo() -> Iterator[StationsRepo]:
    conn = db.connect(get_settings().database_url)
    try:
        yield StationsRepo(conn)
    finally:
        conn.close()


@lru_cache
def _http_client() -> httpx.Client:
    return httpx.Client()


def get_router() -> Router:
    """Un routeur neuf par requête : il retient s'il a dû se replier sur le vol d'oiseau."""
    settings = get_settings()
    valhalla = ValhallaRouter(
        _http_client(),
        settings.valhalla_url,
        settings.valhalla_timeout_s,
        budget_s=settings.valhalla_budget_s,
    )
    return FallbackRouter(valhalla, CrowFlightRouter())


def get_now() -> datetime:
    return datetime.now(UTC)


Repo = Annotated[StationsRepo, Depends(get_repo)]
Now = Annotated[datetime, Depends(get_now)]


@app.exception_handler(psycopg.OperationalError)
def database_down(request: Request, error: psycopg.OperationalError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": "base de données indisponible"})


# --- Réponses --------------------------------------------------------------------


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    last_price_update: datetime | None
    feed_age_min: int | None


class StationOut(BaseModel):
    id: int
    position: LatLon
    address: str
    postcode: str
    city: str


class NearbyStationOut(StationOut):
    price: float
    price_updated_at: datetime
    price_age_h: float
    stale: bool
    open_now: bool | None


class StationsOut(BaseModel):
    stations: list[NearbyStationOut]
    data_source: str
    data_date: datetime | None


class ProposalOut(BaseModel):
    station: StationOut
    open_at_arrival: bool | None
    price: float
    price_age_h: float
    stale: bool
    detour_km: float
    detour_min: float
    distance_km: float
    fill_cost: float
    detour_cost: float
    real_cost: float
    savings: float
    time_cost: float


class ProposalsOut(BaseModel):
    proposals: list[ProposalOut]
    autonomy: Autonomy
    approximate: bool
    reason: str | None
    data_source: str
    data_date: datetime | None


def _proposal_out(item: StationProposal) -> ProposalOut:
    return ProposalOut(
        station=StationOut(**item.station.model_dump(include=set(StationOut.model_fields))),
        open_at_arrival=item.open_at_arrival,
        **item.proposal.model_dump(exclude={"station_id"}),
    )


# --- Routes ----------------------------------------------------------------------


@app.get("/v1/health")
def health(repo: Repo, now: Now) -> HealthOut:
    """`degraded` si aucun import n'a abouti depuis plus d'une heure."""
    last_ingest = repo.last_ingest()
    age_min = None if last_ingest is None else int((now - last_ingest).total_seconds() // 60)
    fresh = age_min is not None and age_min <= FEED_MAX_AGE_MIN
    return HealthOut(
        status="ok" if fresh else "degraded",
        last_price_update=repo.last_price_update(),
        feed_age_min=age_min,
    )


class NearbyRequest(BaseModel):
    position: LatLon
    fuel: Fuel
    radius_km: float = Field(default=10, gt=0, le=MAX_RADIUS_KM)


@app.post("/v1/stations/nearby")
def stations_nearby(req: NearbyRequest, repo: Repo, now: Now) -> StationsOut:
    """Stations qui vendent `fuel` autour d'un point, les moins chères d'abord.

    La position voyage dans le corps de la requête, jamais dans l'adresse :
    une adresse finit dans les journaux des serveurs intermédiaires.
    """
    rows = repo.near(req.position, req.radius_km, req.fuel)
    out = []
    for row in rows:
        age_h = (now - row.price.updated_at).total_seconds() / 3600
        out.append(
            NearbyStationOut(
                **row.station.model_dump(include=set(StationOut.model_fields)),
                price=row.price.price,
                price_updated_at=row.price.updated_at,
                price_age_h=round(age_h, 1),
                stale=age_h > STALE_AFTER_H,
                open_now=is_open_at(row.station.hours, now),
            )
        )
    return StationsOut(stations=out, data_source=DATA_SOURCE, data_date=repo.last_price_update())


@app.post("/v1/proposals")
def proposals(
    req: ProposalRequest, repo: Repo, now: Now, router: Annotated[Router, Depends(get_router)]
) -> ProposalsOut:
    """Au plus trois stations où faire le plein, classées par coût réel."""
    result = build_proposals(req, repo, router, now)
    return ProposalsOut(
        proposals=[_proposal_out(p) for p in result.proposals],
        autonomy=result.autonomy,
        approximate=result.approximate,
        reason=result.reason,
        data_source=DATA_SOURCE,
        data_date=repo.last_price_update(),
    )
