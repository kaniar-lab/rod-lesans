"""Coût réel d'un plein et classement des stations candidates."""

from datetime import datetime

from rodlesans.models import Candidate, Proposal, Vehicle

STALE_AFTER_H = 72.0
STALE_PENALTY = 1.02
# En dessous de ce détour, une station est « sur la route ».
ON_THE_WAY_KM = 3.0


def _real_cost(c: Candidate, vehicle: Vehicle, liters_to_fill: float) -> tuple[float, float]:
    fill_cost = c.price * liters_to_fill
    detour_cost = c.detour_km * vehicle.consumption_l_100km / 100 * c.price
    return fill_cost, detour_cost


def reference_cost(
    candidates: list[Candidate], vehicle: Vehicle, liters_to_fill: float
) -> float | None:
    """Coût réel à la station où l'on se serait arrêté sans y réfléchir.

    C'est la première station sur la route : la plus proche parmi celles qui ne demandent
    presque pas de détour. S'il n'y en a aucune, la plus proche tout court.
    """
    if not candidates:
        return None
    on_the_way = [c for c in candidates if c.detour_km <= ON_THE_WAY_KM]
    first = min(
        on_the_way or candidates, key=lambda c: (c.distance_km, c.detour_km, c.station_id)
    )
    return sum(_real_cost(first, vehicle, liters_to_fill))


def rank(
    candidates: list[Candidate],
    vehicle: Vehicle,
    liters_to_fill: float,
    now: datetime,
    urgent: bool = False,
    limit: int = 3,
    reference: float | None = None,
    time_value_eur_per_hour: float = 0.0,
) -> list[Proposal]:
    """Classe les candidates par coût réel (ou par distance en mode urgent).

    Les économies se mesurent par rapport à `reference`, le coût à la première station sur
    la route (voir `reference_cost`). Sans `reference`, elle est cherchée parmi les candidates.

    `time_value_eur_per_hour` est une option du conducteur : chaque minute de détour pèse
    alors dans le classement. L'argent dépensé (`real_cost`, `savings`) ne change pas.
    """
    if not candidates:
        return []
    if reference is None:
        reference = reference_cost(candidates, vehicle, liters_to_fill)

    costed = []
    for c in candidates:
        fill_cost, detour_cost = _real_cost(c, vehicle, liters_to_fill)
        age_h = (now - c.price_updated_at).total_seconds() / 3600
        time_cost = c.detour_min * time_value_eur_per_hour / 60
        costed.append((c, fill_cost, detour_cost, fill_cost + detour_cost, age_h, time_cost))

    def sort_key(x):
        c, _, _, real, age_h, time_cost = x
        if urgent:
            return c.distance_km
        return (real * STALE_PENALTY if age_h > STALE_AFTER_H else real) + time_cost

    return [
        Proposal(
            station_id=c.station_id,
            price=c.price,
            price_age_h=round(age_h, 1),
            stale=age_h > STALE_AFTER_H,
            detour_km=c.detour_km,
            detour_min=c.detour_min,
            distance_km=c.distance_km,
            fill_cost=round(fill_cost, 2),
            detour_cost=round(detour_cost, 2),
            real_cost=round(real, 2),
            savings=round(reference - real, 2),
            time_cost=round(time_cost, 2),
        )
        for c, fill_cost, detour_cost, real, age_h, time_cost in sorted(costed, key=sort_key)[
            :limit
        ]
    ]
