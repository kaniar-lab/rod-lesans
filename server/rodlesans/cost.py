"""Coût réel d'un plein et classement des stations candidates."""

from datetime import datetime

from rodlesans.models import Candidate, Proposal, Vehicle

STALE_AFTER_H = 72.0
STALE_PENALTY = 1.02


def _real_cost(c: Candidate, vehicle: Vehicle, liters_to_fill: float) -> tuple[float, float]:
    fill_cost = c.price * liters_to_fill
    detour_cost = c.detour_km * vehicle.consumption_l_100km / 100 * c.price
    return fill_cost, detour_cost


def rank(
    candidates: list[Candidate],
    vehicle: Vehicle,
    liters_to_fill: float,
    now: datetime,
    urgent: bool = False,
    limit: int = 3,
) -> list[Proposal]:
    """Classe les candidates par coût réel (ou par distance en mode urgent).

    Les économies se mesurent par rapport à la candidate au plus petit détour :
    c'est la station où l'on se serait arrêté sans y réfléchir.
    """
    if not candidates:
        return []

    costed = []
    for c in candidates:
        fill_cost, detour_cost = _real_cost(c, vehicle, liters_to_fill)
        age_h = (now - c.price_updated_at).total_seconds() / 3600
        costed.append((c, fill_cost, detour_cost, fill_cost + detour_cost, age_h))

    reference_cost = min(costed, key=lambda x: (x[0].detour_min, x[3]))[3]

    def sort_key(x):
        c, _, _, real, age_h = x
        if urgent:
            return c.distance_km
        return real * STALE_PENALTY if age_h > STALE_AFTER_H else real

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
            savings=round(reference_cost - real, 2),
        )
        for c, fill_cost, detour_cost, real, age_h in sorted(costed, key=sort_key)[:limit]
    ]
