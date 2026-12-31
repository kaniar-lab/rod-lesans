"""Lecture d'un enregistrement du flux officiel « Prix des carburants - flux instantané v2 ».

Champs utilisés, relevés sur un échantillon réel du 31 décembre 2026 :
  id                        entier
  geom                      {"lat": float, "lon": float}
  adresse, cp, ville        texte
  horaires                  texte JSON : {"@automate-24-24": "1" | "", "jour": [...]}
      jour                  {"@id": "1".."7", "@ferme": "1" | "", "horaire": {...} | [...] | absent}
      horaire               {"@ouverture": "08.00", "@fermeture": "19.00"}
  <carburant>_prix          float ou null
  <carburant>_maj           date ISO étiquetée +00:00, mais en heure de Paris ; ou null
  <carburant>_rupture_debut date ISO ou null (non nul = rupture en cours)
avec <carburant> parmi gazole, sp95, sp98, e10, e85, gplc.
"""

import json
from datetime import datetime, time
from zoneinfo import ZoneInfo

from rodlesans.models import DayHours, Fuel, FuelPrice, LatLon, OpeningHours, Station

PARIS = ZoneInfo("Europe/Paris")
FUEL_COLUMNS = {
    "gazole": Fuel.GAZOLE,
    "sp95": Fuel.SP95,
    "sp98": Fuel.SP98,
    "e10": Fuel.E10,
    "e85": Fuel.E85,
    "gplc": Fuel.GPLC,
}
# Hors de cette fourchette (euros par litre), un prix est une faute de saisie.
PRICE_MIN, PRICE_MAX = 0.3, 5.0


def parse_record(record: object) -> Station | None:
    """Transforme un enregistrement en Station. Ne lève jamais : renvoie None si inutilisable."""
    if not isinstance(record, dict):
        return None
    station_id = record.get("id")
    if isinstance(station_id, bool) or not isinstance(station_id, int):
        return None
    position = _position(record.get("geom"))
    if position is None:
        return None
    return Station(
        id=station_id,
        position=position,
        address=_text(record.get("adresse")),
        postcode=_text(record.get("cp")),
        city=_text(record.get("ville")),
        hours=_hours(record.get("horaires")),
        prices=[p for column, fuel in FUEL_COLUMNS.items() if (p := _price(record, column, fuel))],
    )


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _position(geom: object) -> LatLon | None:
    if not isinstance(geom, dict):
        return None
    lat, lon = geom.get("lat"), geom.get("lon")
    if not all(isinstance(v, int | float) and not isinstance(v, bool) for v in (lat, lon)):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return LatLon(lat=lat, lon=lon)


def _date(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    # Le flux étiquette « +00:00 » des heures saisies en heure de Paris (constaté le
    # 31/12/2026 : des prix datés d'une heure dans le futur). On lit donc l'heure affichée
    # comme une heure de Paris, quel que soit le fuseau annoncé.
    return parsed.replace(tzinfo=PARIS)


def _price(record: dict, column: str, fuel: Fuel) -> FuelPrice | None:
    price = record.get(f"{column}_prix")
    if isinstance(price, bool) or not isinstance(price, int | float):
        return None
    if not PRICE_MIN <= price <= PRICE_MAX:
        return None
    updated_at = _date(record.get(f"{column}_maj"))
    if updated_at is None:
        return None
    return FuelPrice(
        fuel=fuel,
        price=float(price),
        updated_at=updated_at,
        out_of_stock=record.get(f"{column}_rupture_debut") is not None,
    )


def _clock(value: object) -> time | None:
    if not isinstance(value, str):
        return None
    try:
        hour, minute = value.replace(":", ".").split(".")
        return time(int(hour), int(minute))
    except ValueError:
        return None


def _slots(horaire: object) -> list[tuple[time, time]]:
    items = horaire if isinstance(horaire, list) else [horaire]
    slots = []
    for item in items:
        if not isinstance(item, dict):
            continue
        opening, closing = _clock(item.get("@ouverture")), _clock(item.get("@fermeture"))
        if opening is not None and closing is not None:
            slots.append((opening, closing))
    return slots


def _hours(raw: object) -> OpeningHours | None:
    if not isinstance(raw, str):
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    always_open = data.get("@automate-24-24") == "1"
    jours = data.get("jour")
    if isinstance(jours, dict):
        jours = [jours]
    if not isinstance(jours, list):
        return OpeningHours(always_open=True, days={}) if always_open else None

    days: dict[int, DayHours] = {}
    for jour in jours:
        if not isinstance(jour, dict):
            continue
        try:
            day_id = int(jour.get("@id"))
        except (TypeError, ValueError):
            continue
        if not 1 <= day_id <= 7:
            continue
        closed = jour.get("@ferme") == "1"
        days[day_id] = DayHours(closed=closed, slots=[] if closed else _slots(jour.get("horaire")))
    if not days and not always_open:
        return None
    return OpeningHours(always_open=always_open, days=days)
