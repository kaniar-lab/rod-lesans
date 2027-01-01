"""Types partagés par tout le serveur."""

from datetime import datetime, time
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class Fuel(StrEnum):
    GAZOLE = "GAZOLE"
    SP95 = "SP95"
    SP98 = "SP98"
    E10 = "E10"
    E85 = "E85"
    GPLC = "GPLC"


class Gauge(StrEnum):
    FULL = "FULL"
    THREE_QUARTERS = "THREE_QUARTERS"
    HALF = "HALF"
    QUARTER = "QUARTER"
    RESERVE = "RESERVE"


class LatLon(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class Vehicle(BaseModel):
    fuel: Fuel
    tank_l: float = Field(gt=0)
    consumption_l_100km: float = Field(gt=0)


class Remaining(BaseModel):
    """Ce qu'il reste dans le réservoir : en km, en minutes de route, ou à la jauge."""

    kind: Literal["km", "minutes", "gauge"]
    value: Gauge | float

    @model_validator(mode="after")
    def _value_matches_kind(self) -> "Remaining":
        if self.kind == "gauge":
            if not isinstance(self.value, Gauge):
                raise ValueError("une jauge attend FULL, THREE_QUARTERS, HALF, QUARTER ou RESERVE")
        elif isinstance(self.value, Gauge) or self.value < 0:
            raise ValueError("km et minutes attendent un nombre positif ou nul")
        return self


class Autonomy(BaseModel):
    range_km: float
    safe_range_km: float
    liters_to_fill: float
    urgent: bool


class Candidate(BaseModel):
    """Une station candidate, avant calcul du coût."""

    station_id: int
    price: float
    price_updated_at: datetime
    detour_km: float
    detour_min: float
    distance_km: float


class Proposal(BaseModel):
    """Une station proposée, avec son coût réel. Montants en euros, arrondis au centime."""

    station_id: int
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
    # Valeur du temps de détour, quand le conducteur a choisi de la compter (0 sinon).
    # Elle sert au classement ; elle n'entre ni dans `real_cost` ni dans `savings`.
    time_cost: float = 0.0


class DayHours(BaseModel):
    closed: bool
    slots: list[tuple[time, time]]


class OpeningHours(BaseModel):
    """Horaires d'une station. Clé de `days` : 1 = lundi … 7 = dimanche."""

    always_open: bool
    days: dict[int, DayHours]


class FuelPrice(BaseModel):
    fuel: Fuel
    price: float
    updated_at: datetime
    out_of_stock: bool


class Station(BaseModel):
    id: int
    position: LatLon
    address: str
    postcode: str
    city: str
    hours: OpeningHours | None
    prices: list[FuelPrice]
