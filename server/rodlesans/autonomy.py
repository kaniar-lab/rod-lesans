"""Autonomie restante et marge de sécurité."""

from rodlesans.models import Autonomy, Gauge, Remaining, Vehicle

# Bas de la fourchette de chaque position de jauge, en fraction du réservoir.
GAUGE_LOW_FRACTION = {
    Gauge.FULL: 0.875,
    Gauge.THREE_QUARTERS: 0.625,
    Gauge.HALF: 0.375,
    Gauge.QUARTER: 0.125,
    Gauge.RESERVE: 0.05,
}
MINUTES_SPEED_KMH = 60.0
MARGIN_FRACTION = 0.15
MARGIN_MIN_KM = 30.0
URGENT_BELOW_KM = 5.0


def compute_autonomy(vehicle: Vehicle, remaining: Remaining) -> Autonomy:
    if remaining.kind == "gauge":
        liters_left = GAUGE_LOW_FRACTION[remaining.value] * vehicle.tank_l
        range_km = liters_left / vehicle.consumption_l_100km * 100
    else:
        range_km = float(remaining.value)
        if remaining.kind == "minutes":
            range_km = range_km * MINUTES_SPEED_KMH / 60
        liters_left = range_km * vehicle.consumption_l_100km / 100

    margin_km = max(MARGIN_FRACTION * range_km, MARGIN_MIN_KM)
    safe_range_km = max(range_km - margin_km, 0.0)
    liters_to_fill = min(max(vehicle.tank_l - liters_left, 0.0), vehicle.tank_l)
    return Autonomy(
        range_km=range_km,
        safe_range_km=safe_range_km,
        liters_to_fill=liters_to_fill,
        urgent=safe_range_km < URGENT_BELOW_KM,
    )
