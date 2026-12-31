"""Contrôles du trajet de validation (voir scripts/trajet_test.py)."""

COST_TOLERANCE_EUR = 0.10


def check_proposals(body: dict, consumption_l_100km: float) -> list[str]:
    """Contrôles 1 à 3 sur une réponse de POST /v1/proposals. Renvoie la liste des échecs."""
    proposals = body.get("proposals", [])
    if not proposals:
        return [f"aucune proposition (raison : {body.get('reason')})"]

    failures = []
    safe_range_km = body["autonomy"]["safe_range_km"]
    liters = body["autonomy"]["liters_to_fill"]
    for p in proposals:
        sid = p["station"]["id"]
        if p["distance_km"] > safe_range_km:
            failures.append(
                f"station {sid} hors de portée : {p['distance_km']:.1f} km > {safe_range_km:.1f} km"
            )
        expected = p["price"] * liters + p["detour_km"] * consumption_l_100km / 100 * p["price"]
        if abs(p["real_cost"] - expected) > COST_TOLERANCE_EUR:
            failures.append(
                f"station {sid} : coût réel {p['real_cost']:.2f} € au lieu de {expected:.2f} €"
            )
    return failures


def check_listed(proposal: dict, nearby_body: dict) -> str | None:
    """Contrôle 4 : la station proposée doit figurer parmi les stations sans rupture alentour."""
    sid = proposal["station"]["id"]
    if sid in {s["id"] for s in nearby_body.get("stations", [])}:
        return None
    return f"station {sid} proposée alors qu'elle est en rupture ou introuvable"
