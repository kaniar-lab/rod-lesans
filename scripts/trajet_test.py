#!/usr/bin/env python3
"""Trajet de validation : Roissy-en-Brie → Lyon, E10, 50 L, 6 L/100 km, un quart de réservoir.

    python scripts/trajet_test.py --url http://localhost:8000

Code de sortie 0 si les quatre contrôles du cahier des charges (§ 4.3) passent.
"""

import argparse
import json
import sys
import time

import httpx

from rodlesans.validation import check_listed, check_proposals

CONSUMPTION = 6.0
REQUEST = {
    "position": {"lat": 48.7906, "lon": 2.6519},  # Roissy-en-Brie
    "destination": {"lat": 45.7640, "lon": 4.8357},  # Lyon
    "vehicle": {"fuel": "E10", "tank_l": 50, "consumption_l_100km": CONSUMPTION},
    "remaining": {"kind": "gauge", "value": "QUARTER"},
}
MAX_SECONDS = 3.0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--repeat", type=int, default=10, help="appels pour mesurer le temps")
    parser.add_argument(
        "--require-exact",
        action="store_true",
        help="échoue si les distances sont approximatives (Valhalla n'a pas répondu)",
    )
    parser.add_argument("--dump", action="store_true", help="affiche la réponse brute")
    args = parser.parse_args()

    failures: list[str] = []
    with httpx.Client(base_url=args.url, timeout=30) as client:
        response = client.post("/v1/proposals", json=REQUEST)
        response.raise_for_status()
        body = response.json()
        if args.dump:
            print(json.dumps(body, ensure_ascii=False, indent=1))
        failures += check_proposals(body, CONSUMPTION)

        for p in body.get("proposals", []):
            nearby = client.post(
                "/v1/stations/nearby",
                json={"position": p["station"]["position"], "fuel": "E10", "radius_km": 1},
            )
            nearby.raise_for_status()
            if (failure := check_listed(p, nearby.json())) is not None:
                failures.append(failure)

        durations = []
        for _ in range(args.repeat):
            start = time.perf_counter()
            client.post("/v1/proposals", json=REQUEST).raise_for_status()
            durations.append(time.perf_counter() - start)

    for p in body.get("proposals", []):
        s = p["station"]
        print(
            f"  {s['city'] or '?':<28} {p['price']:.3f} €/L  à {p['distance_km']:5.1f} km"
            f"  détour {p['detour_min']:4.1f} min  coût réel {p['real_cost']:6.2f} €"
            f"  économie {p['savings']:5.2f} €{'  (prix ancien)' if p['stale'] else ''}"
        )
    note = "  — distances approximatives (Valhalla absent)" if body["approximate"] else ""
    print(f"  autonomie sûre : {body['autonomy']['safe_range_km']:.1f} km{note}")
    if args.require_exact and body["approximate"]:
        failures.append("distances approximatives : Valhalla n'a pas répondu")
    if durations:
        slowest = max(durations)
        print(f"  temps de réponse : le plus lent {slowest:.2f} s sur {len(durations)} appels")
        if slowest > MAX_SECONDS:
            failures.append(f"réponse trop lente : {slowest:.2f} s > {MAX_SECONDS:.0f} s")

    for failure in failures:
        print(f"ÉCHEC : {failure}")
    print("tous les contrôles sont réussis" if not failures else f"{len(failures)} échec(s)")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
