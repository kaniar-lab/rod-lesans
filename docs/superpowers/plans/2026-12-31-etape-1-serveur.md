# Rod Lésans — Étape 1, partie serveur — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Un serveur qui, à partir d'une position, d'une voiture et d'une autonomie, renvoie au plus trois stations classées par coût réel.

**Architecture:** Un service FastAPI lit les stations dans PostgreSQL/PostGIS, alimenté toutes les 10 minutes par le flux officiel des prix. Les distances et détours viennent de Valhalla, avec un repli à vol d'oiseau s'il ne répond pas. Les calculs (autonomie, coût, horaires) sont des fonctions pures, testées sans base ni réseau.

**Tech Stack:** Python 3.12, FastAPI, Pydantic 2, httpx, psycopg 3, PostgreSQL 16 + PostGIS 3, Valhalla, pytest, ruff, Docker Compose.

**Spec:** `docs/cahier-des-charges.md` (§ 3, 4, 5, 6.1, 7).

**Périmètre :** ce plan couvre le serveur seul. L'application Flutter (carte, saisie, patte graphique, ouverture dans Maps / Waze / Plans : exigences F1, F3 carte, F7, F8, F9) fait l'objet d'un second plan, écrit une fois ce serveur en état de marche.

## Global Constraints

- Code sous licence GPL v3. Identifiants en anglais, messages et documentation en français.
- Règles de `CONTRIBUTING.md` : chaque tâche se fait sur une branche courte, fusionnée dans `dev` par demande de fusion. Rien ne va directement sur `main`.
- Les tests unitaires tournent après chaque envoi de commit (`.github/workflows/tests.yml`). Une tâche n'est finie que lorsqu'ils sont verts sur GitHub.
- Tout bug rencontré en route donne d'abord un test qui le reproduit, puis la correction. Le test reste dans la suite.
- Tout le serveur vit dans `server/`. Paquet Python : `rodlesans`.
- Carburants : exactement `GAZOLE`, `SP95`, `SP98`, `E10`, `E85`, `GPLC`.
- Marge de sécurité : on retire `max(15 % de l'autonomie, 30 km)`.
- Jauge approximative : on calcule sur le bas de la fourchette.
- Couloir de recherche : 5 km, élargi à 10 puis 20 km s'il y a moins de 3 candidates.
- Détour calculé sur 20 candidates au plus. Trois propositions au plus.
- Un prix de plus de 3 jours est signalé (`stale: true`) et pénalisé de 2 % au classement.
- Coût réel = prix × litres à mettre + litres du détour × prix. Écart toléré avec le calcul manuel : 0,10 €.
- Réponse en moins de 3 secondes (délai Valhalla : 2 s, puis repli).
- La position de l'utilisateur n'est jamais écrite en base ni dans les journaux.
- Chaque réponse porte la source et la date des données (`data_source`, `data_date`).
- Ne jamais aspirer prix-carburants.gouv.fr ; seule source des prix : le jeu de données ouvert.

## Review Focus

1. **Valhalla ne répond pas** : l'utilisateur attend quand même des propositions. Repli à vol d'oiseau × 1,3, avec `approximate: true` (Task 8, Task 9).
2. **Autonomie quasi nulle** (« réserve », 0 km) : on attend la station la plus proche, pas une liste vide (Task 2, Task 9).
3. **Enregistrement du flux incomplet** (pas de coordonnées, prix vide, date illisible) : la station est ignorée, l'import continue (Task 5).
4. **Aucune station dans le couloir** : on élargit, puis on renvoie une liste vide avec une raison lisible, jamais une erreur 500 (Task 9, Task 10).
5. **Flux en panne depuis des heures** : `/v1/health` l'indique, et `data_date` montre l'âge réel des prix (Task 7, Task 10).

---

## Structure des fichiers

```
server/
  pyproject.toml
  Dockerfile
  rodlesans/
    config.py          réglages lus dans l'environnement
    models.py          types partagés
    autonomy.py        autonomie et marge
    cost.py            coût réel et classement
    opening.py         horaires d'ouverture
    geo.py             distances, polylignes
    feed/parser.py     un enregistrement du flux → Station
    feed/ingest.py     téléchargement et mise en base
    db.py              connexion et migrations
    stations_repo.py   requêtes géographiques
    routing.py         client Valhalla et repli
    proposals.py       assemblage des propositions
    api.py             routes HTTP
  migrations/001_init.sql
  tests/               un fichier de test par module
  tests/fixtures/feed_sample.json
docker-compose.yml
.github/workflows/tests.yml   (déjà en place)
scripts/trajet_test.py
```

---

### Task 1: Squelette du serveur

**Files:**
- Create: `server/pyproject.toml`, `server/rodlesans/__init__.py`, `server/rodlesans/config.py`, `server/rodlesans/api.py`, `server/tests/test_health.py`, `docker-compose.yml`

**Interfaces:**
- Consumes: `.github/workflows/tests.yml` (déjà en place : installe `server[dev]`, lance `ruff check server` puis `pytest server -m "not integration"`).
- Produces: `rodlesans.config.Settings` (champs : `database_url: str`, `valhalla_url: str`, `feed_url: str`, `valhalla_timeout_s: float = 2.0`), `rodlesans.config.get_settings() -> Settings`, `rodlesans.api.app` (FastAPI).

- [ ] **Step 1: Write the failing test**

```python
from fastapi.testclient import TestClient
from rodlesans.api import app

def test_health_answers():
    r = TestClient(app).get("/v1/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
```

- [ ] **Step 2: Run** `cd server && pytest tests/test_health.py -v` — Expected: FAIL (module absent).
- [ ] **Step 3: Créer `pyproject.toml`** (Python ≥ 3.12 ; dépendances : fastapi, uvicorn, pydantic, pydantic-settings, httpx, psycopg[binary] ; dev : pytest, ruff), `Settings` lu par variables d'environnement préfixées `RODLESANS_`, et `GET /v1/health` qui renvoie `{"status": "ok"}`.
- [ ] **Step 4: Créer `docker-compose.yml`** avec un service `db` (`postgis/postgis:16-3.4`, base `rodlesans`) et un service `valhalla` (image `ghcr.io/valhalla/valhalla`, extrait Île-de-France pour le développement).
- [ ] **Step 5: Déclarer** dans `pyproject.toml` le groupe optionnel `dev` (pytest, ruff) et le marqueur pytest `integration`, pour que le workflow existant puisse installer et lancer la suite.
- [ ] **Step 6: Run** `pytest -v && ruff check .` — Expected: PASS.
- [ ] **Step 7: Commit** `feat(server): squelette et santé`, pousser, et vérifier que le contrôle `tests` est vert sur GitHub.

---

### Task 2: Types et autonomie

**Files:**
- Create: `server/rodlesans/models.py`, `server/rodlesans/autonomy.py`, `server/tests/test_autonomy.py`

**Interfaces:**
- Produces:
  - `Fuel` (StrEnum : `GAZOLE, SP95, SP98, E10, E85, GPLC`)
  - `Gauge` (StrEnum : `FULL, THREE_QUARTERS, HALF, QUARTER, RESERVE`)
  - `LatLon(lat: float, lon: float)`
  - `Vehicle(fuel: Fuel, tank_l: float, consumption_l_100km: float)`
  - `Remaining(kind: Literal["km", "minutes", "gauge"], value: float | Gauge)`
  - `Autonomy(range_km: float, safe_range_km: float, liters_to_fill: float, urgent: bool)`
  - `compute_autonomy(vehicle: Vehicle, remaining: Remaining) -> Autonomy`

Valeurs fixées : fraction basse de la jauge `FULL 0.875, THREE_QUARTERS 0.625, HALF 0.375, QUARTER 0.125, RESERVE 0.05`. Minutes → km à 60 km/h. `urgent` est vrai quand `safe_range_km < 5`. `liters_to_fill = tank_l − litres restants`, borné entre 0 et `tank_l`.

- [ ] **Step 1: Write the failing tests**

```python
import pytest
from rodlesans.autonomy import compute_autonomy
from rodlesans.models import Fuel, Gauge, Remaining, Vehicle

CAR = Vehicle(fuel=Fuel.E10, tank_l=50, consumption_l_100km=6.0)

def test_km_input_keeps_30_km_margin():
    a = compute_autonomy(CAR, Remaining(kind="km", value=150))
    assert a.range_km == 150
    assert a.safe_range_km == 120          # max(22.5, 30) retiré
    assert a.liters_to_fill == pytest.approx(41.0)
    assert a.urgent is False

def test_long_range_uses_15_percent_margin():
    a = compute_autonomy(CAR, Remaining(kind="km", value=600))
    assert a.safe_range_km == pytest.approx(510)

def test_quarter_gauge_uses_low_bound():
    a = compute_autonomy(CAR, Remaining(kind="gauge", value=Gauge.QUARTER))
    assert a.range_km == pytest.approx(104.17, abs=0.01)   # 6.25 L
    assert a.liters_to_fill == pytest.approx(43.75)

def test_minutes_convert_at_60_kmh():
    a = compute_autonomy(CAR, Remaining(kind="minutes", value=90))
    assert a.range_km == 90

def test_reserve_keeps_a_margin_and_empty_tank_is_urgent():
    a = compute_autonomy(CAR, Remaining(kind="gauge", value=Gauge.RESERVE))
    assert a.safe_range_km == pytest.approx(11.67, abs=0.01)
    assert a.urgent is False
    z = compute_autonomy(CAR, Remaining(kind="km", value=0))
    assert z.safe_range_km == 0 and z.urgent is True

def test_rejects_non_positive_consumption():
    with pytest.raises(ValueError):
        Vehicle(fuel=Fuel.E10, tank_l=50, consumption_l_100km=0)
```

- [ ] **Step 2: Run** `pytest tests/test_autonomy.py -v` — Expected: FAIL.
- [ ] **Step 3: Implémenter** les types (modèles Pydantic, `tank_l` et `consumption_l_100km` strictement positifs) et `compute_autonomy`.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat(server): autonomie et marge de sécurité`.

---

### Task 3: Coût réel et classement

**Files:**
- Create: `server/rodlesans/cost.py`, `server/tests/test_cost.py`
- Modify: `server/rodlesans/models.py`

**Interfaces:**
- Consumes: `Vehicle`, `Autonomy`.
- Produces:
  - `Candidate(station_id: int, price: float, price_updated_at: datetime, detour_km: float, detour_min: float, distance_km: float)`
  - `Proposal(station_id: int, price: float, price_age_h: float, stale: bool, detour_km: float, detour_min: float, distance_km: float, fill_cost: float, detour_cost: float, real_cost: float, savings: float)`
  - `rank(candidates: list[Candidate], vehicle: Vehicle, liters_to_fill: float, now: datetime, urgent: bool = False, limit: int = 3) -> list[Proposal]`

Règles : `stale` si le prix a plus de 72 h. Classement par `real_cost × 1.02` si `stale`, sinon `real_cost`. La référence des économies est la candidate au plus petit `detour_min` ; `savings = real_cost(référence) − real_cost(proposition)`, donc 0 pour la référence et possiblement négatif. En mode `urgent`, le classement se fait par `distance_km` seulement. Montants arrondis au centime dans la sortie, jamais avant le classement.

- [ ] **Step 1: Write the failing tests**

```python
from datetime import datetime, timedelta, timezone
import pytest
from rodlesans.cost import rank
from rodlesans.models import Candidate, Fuel, Vehicle

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
CAR = Vehicle(fuel=Fuel.E10, tank_l=50, consumption_l_100km=6.0)

def cand(sid, price, detour_km, detour_min, age_h=1, distance_km=10):
    return Candidate(station_id=sid, price=price,
                     price_updated_at=NOW - timedelta(hours=age_h),
                     detour_km=detour_km, detour_min=detour_min,
                     distance_km=distance_km)

def test_real_cost_matches_manual_computation():
    [p] = rank([cand(1, 1.800, 8, 9)], CAR, liters_to_fill=40, now=NOW)
    assert p.fill_cost == pytest.approx(72.00)
    assert p.detour_cost == pytest.approx(0.86, abs=0.01)   # 8 km × 6 L/100 × 1.80
    assert p.real_cost == pytest.approx(72.86, abs=0.01)

def test_far_cheap_station_can_lose_to_near_one():
    near = cand(1, 1.800, 0.5, 1)
    far = cand(2, 1.795, 40, 35)          # 0,5 centime de moins, 40 km de détour
    assert [p.station_id for p in rank([far, near], CAR, 40, NOW)] == [1, 2]

def test_savings_are_relative_to_smallest_detour():
    ref = cand(1, 1.900, 0, 0)
    best = cand(2, 1.750, 3, 4)
    props = {p.station_id: p for p in rank([ref, best], CAR, 40, NOW)}
    assert props[1].savings == 0
    assert props[2].savings == pytest.approx(5.69, abs=0.01)

def test_stale_price_is_flagged_and_penalized():
    fresh = cand(1, 1.800, 0, 0)
    old = cand(2, 1.790, 0, 0, age_h=100)   # moins cher mais vieux de 4 jours
    props = rank([old, fresh], CAR, 40, NOW)
    assert [p.station_id for p in props] == [1, 2]
    assert props[1].stale is True and props[0].stale is False

def test_urgent_ranks_by_distance_only():
    props = rank([cand(1, 1.5, 0, 0, distance_km=9), cand(2, 2.2, 0, 0, distance_km=2)],
                 CAR, 40, NOW, urgent=True)
    assert [p.station_id for p in props] == [2, 1]

def test_limit_and_empty():
    assert rank([], CAR, 40, NOW) == []
    assert len(rank([cand(i, 1.8, i, i) for i in range(1, 8)], CAR, 40, NOW)) == 3
```

- [ ] **Step 2: Run** `pytest tests/test_cost.py -v` — Expected: FAIL.
- [ ] **Step 3: Implémenter** `Candidate`, `Proposal` et `rank`.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat(server): coût réel et classement`.

---

### Task 4: Horaires d'ouverture

**Files:**
- Create: `server/rodlesans/opening.py`, `server/tests/test_opening.py`
- Modify: `server/rodlesans/models.py`

**Interfaces:**
- Produces:
  - `DayHours(closed: bool, slots: list[tuple[time, time]])`
  - `OpeningHours(always_open: bool, days: dict[int, DayHours])` — clé 1 = lundi … 7 = dimanche
  - `is_open_at(hours: OpeningHours | None, when: datetime) -> bool | None`

`when` est converti en heure de Paris (`Europe/Paris`). Résultat `None` quand les horaires sont inconnus (pas d'horaires, ou jour absent) : la station est alors gardée et signalée, jamais écartée. Un créneau dont la fermeture est avant l'ouverture passe minuit.

- [ ] **Step 1: Write the failing tests**

```python
from datetime import datetime, time
from zoneinfo import ZoneInfo
from rodlesans.models import DayHours, OpeningHours
from rodlesans.opening import is_open_at

PARIS = ZoneInfo("Europe/Paris")
WEEK = OpeningHours(always_open=False, days={
    4: DayHours(closed=False, slots=[(time(6, 0), time(22, 0))]),     # jeudi
    5: DayHours(closed=False, slots=[(time(20, 0), time(2, 0))]),     # vendredi, passe minuit
    7: DayHours(closed=True, slots=[]),
})

def at(day, h, m=0):
    return datetime(2026, 12, day, h, m, tzinfo=PARIS)   # 31 déc. 2026 = jeudi

def test_open_inside_slot_closed_outside():
    assert is_open_at(WEEK, at(31, 12)) is True
    assert is_open_at(WEEK, at(31, 23)) is False

def test_always_open_wins():
    assert is_open_at(OpeningHours(always_open=True, days={}), at(31, 3)) is True

def test_closed_day():
    assert is_open_at(WEEK, at(27, 12)) is False          # dimanche

def test_slot_crossing_midnight():
    assert is_open_at(WEEK, datetime(2027, 1, 2, 1, 0, tzinfo=PARIS)) is True   # samedi 1 h

def test_unknown_hours_return_none():
    assert is_open_at(None, at(31, 12)) is None
    assert is_open_at(WEEK, at(30, 12)) is None           # mercredi absent

def test_utc_input_is_converted_to_paris():
    assert is_open_at(WEEK, datetime(2026, 12, 31, 21, 30, tzinfo=ZoneInfo("UTC"))) is False
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implémenter** les types et `is_open_at`.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat(server): horaires d'ouverture`.

---

### Task 5: Lecture du flux officiel

**Files:**
- Create: `server/rodlesans/feed/__init__.py`, `server/rodlesans/feed/parser.py`, `server/tests/fixtures/feed_sample.json`, `server/tests/test_feed_parser.py`
- Modify: `server/rodlesans/models.py`

**Interfaces:**
- Consumes: `Fuel`, `LatLon`, `OpeningHours`.
- Produces:
  - `FuelPrice(fuel: Fuel, price: float, updated_at: datetime, out_of_stock: bool)`
  - `Station(id: int, position: LatLon, address: str, postcode: str, city: str, hours: OpeningHours | None, prices: list[FuelPrice])`
  - `parse_record(record: dict) -> Station | None`

- [ ] **Step 1: Capturer un échantillon réel.** Télécharger 50 enregistrements de l'export JSON du jeu « Prix des carburants en France - Flux instantané - v2 » (data.economie.gouv.fr) dans `tests/fixtures/feed_sample.json`. Y ajouter à la main trois enregistrements abîmés : un sans coordonnées, un avec un prix vide, un avec une date illisible.
- [ ] **Step 2: Relever les noms de champs réels** en tête de `parser.py`, dans un commentaire. Noms attendus, à confirmer sur l'échantillon : `id`, `geom` (`lat`, `lon`), `adresse`, `cp`, `ville`, `horaires`, `horaires_automate_24_24`, `<carburant>_prix`, `<carburant>_maj`, `<carburant>_rupture_debut`, avec `<carburant>` parmi `gazole, sp95, sp98, e10, e85, gplc`. Si un nom diffère, adapter les tests ci-dessous avant de coder.
- [ ] **Step 3: Write the failing tests**

```python
import json
from pathlib import Path
from rodlesans.feed.parser import parse_record
from rodlesans.models import Fuel

RECORDS = json.loads(Path(__file__).parent.joinpath("fixtures/feed_sample.json").read_text("utf-8"))

def test_valid_record_becomes_station():
    s = parse_record(RECORDS[0])
    assert s is not None and s.id > 0
    assert 41.0 < s.position.lat < 51.5 or s.position.lat < 0   # métropole ou outre-mer
    assert all(0.3 < p.price < 5.0 for p in s.prices)
    assert all(p.updated_at.tzinfo is not None for p in s.prices)

def test_only_known_fuels_are_kept():
    for r in RECORDS:
        s = parse_record(r)
        if s:
            assert {p.fuel for p in s.prices} <= set(Fuel)

def test_record_without_coordinates_is_skipped():
    assert parse_record({"id": 1, "geom": None}) is None

def test_empty_price_drops_that_fuel_only():
    r = dict(RECORDS[0], gazole_prix=None)
    s = parse_record(r)
    assert s is not None and Fuel.GAZOLE not in {p.fuel for p in s.prices}

def test_unreadable_date_drops_that_fuel_only():
    r = dict(RECORDS[0], sp98_prix=1.9, sp98_maj="pas une date")
    assert Fuel.SP98 not in {p.fuel for p in parse_record(r).prices}

def test_ongoing_shortage_is_flagged():
    r = dict(RECORDS[0], e10_prix=1.8, e10_maj="2026-12-30T10:00:00+01:00",
             e10_rupture_debut="2026-12-31T08:00:00+01:00")
    e10 = next(p for p in parse_record(r).prices if p.fuel is Fuel.E10)
    assert e10.out_of_stock is True

def test_garbage_never_raises():
    for bad in ({}, {"id": "x"}, {"id": 3, "geom": {"lat": "a", "lon": 2}}):
        assert parse_record(bad) is None
```

- [ ] **Step 4: Run** — Expected: FAIL.
- [ ] **Step 5: Implémenter** `parse_record`. Il ne lève jamais d'exception. Les dates sans fuseau sont lues en heure de Paris. Les horaires illisibles donnent `hours=None`.
- [ ] **Step 6: Run** — Expected: PASS.
- [ ] **Step 7: Commit** `feat(server): lecture du flux officiel`.

---

### Task 6: Base de données et recherche géographique

**Files:**
- Create: `server/migrations/001_init.sql`, `server/rodlesans/db.py`, `server/rodlesans/stations_repo.py`, `server/tests/conftest.py`, `server/tests/test_stations_repo.py`

**Interfaces:**
- Consumes: `Station`, `FuelPrice`, `Fuel`, `LatLon`.
- Produces:
  - `db.connect(database_url: str) -> psycopg.Connection`
  - `db.migrate(conn) -> None`
  - `StationRow(station: Station, price: FuelPrice)`
  - `StationsRepo(conn)` avec :
    - `upsert(stations: list[Station]) -> int`
    - `near(center: LatLon, radius_km: float, fuel: Fuel) -> list[StationRow]`
    - `along(line: list[LatLon], corridor_km: float, fuel: Fuel) -> list[StationRow]`
    - `last_price_update() -> datetime | None`

Tables : `stations(id bigint primary key, geom geography(Point,4326), address, postcode, city, hours jsonb, updated_at)`, `prices(station_id, fuel, price numeric(5,3), updated_at timestamptz, out_of_stock boolean, primary key(station_id, fuel))`, `price_history(station_id, fuel, price, updated_at, primary key(station_id, fuel, updated_at))`. Index GiST sur `stations.geom`. `near` et `along` ne renvoient que les stations qui vendent `fuel` et qui ne sont pas en rupture. `upsert` ajoute une ligne à `price_history` seulement quand le prix ou sa date change.

- [ ] **Step 1: Write the failing tests** (marqués `@pytest.mark.integration`, base fournie par le service `db` de Docker Compose ; `conftest.py` crée un schéma vide par test)

```python
def test_near_filters_by_radius_fuel_and_shortage(repo, make_station):
    repo.upsert([
        make_station(1, 48.80, 2.65, e10=1.80),
        make_station(2, 48.80, 2.66, gazole=1.70),                 # autre carburant
        make_station(3, 48.80, 2.67, e10=1.75, out_of_stock=True),
        make_station(4, 45.76, 4.84, e10=1.60),                    # Lyon
    ])
    rows = repo.near(LatLon(lat=48.80, lon=2.65), radius_km=10, fuel=Fuel.E10)
    assert [r.station.id for r in rows] == [1]

def test_along_keeps_stations_inside_corridor(repo, make_station):
    repo.upsert([make_station(1, 48.80, 2.70, e10=1.8),            # ~0 km de la ligne
                 make_station(2, 48.90, 2.70, e10=1.8)])           # ~11 km au nord
    line = [LatLon(lat=48.80, lon=2.60), LatLon(lat=48.80, lon=2.80)]
    assert [r.station.id for r in repo.along(line, 5, Fuel.E10)] == [1]
    assert {r.station.id for r in repo.along(line, 20, Fuel.E10)} == {1, 2}

def test_upsert_updates_price_and_writes_history_once(repo, make_station, conn):
    repo.upsert([make_station(1, 48.8, 2.6, e10=1.80)])
    repo.upsert([make_station(1, 48.8, 2.6, e10=1.80)])            # identique
    repo.upsert([make_station(1, 48.8, 2.6, e10=1.85, hours_later=1)])
    assert repo.near(LatLon(lat=48.8, lon=2.6), 1, Fuel.E10)[0].price.price == 1.85
    assert conn.execute("select count(*) from price_history").fetchone()[0] == 2

def test_last_price_update_is_none_on_empty_base(repo):
    assert repo.last_price_update() is None
```

- [ ] **Step 2: Run** `docker compose up -d db && pytest -m integration tests/test_stations_repo.py -v` — Expected: FAIL.
- [ ] **Step 3: Écrire** `001_init.sql`, `db.py`, `stations_repo.py`. `along` passe la ligne à PostGIS en WKT et filtre avec `ST_DWithin`.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat(server): base PostGIS et recherche géographique`.

---

### Task 7: Import automatique des prix

**Files:**
- Create: `server/rodlesans/feed/ingest.py`, `server/tests/test_ingest.py`
- Modify: `docker-compose.yml`

**Interfaces:**
- Consumes: `parse_record`, `StationsRepo.upsert`, `Settings.feed_url`.
- Produces:
  - `IngestReport(received: int, stored: int, skipped: int)`
  - `ingest(repo: StationsRepo, client: httpx.Client, feed_url: str) -> IngestReport`
  - Commande `python -m rodlesans.feed.ingest` (un import, code de sortie 1 en cas d'échec).

- [ ] **Step 1: Write the failing tests** (client `httpx.MockTransport`, dépôt factice en mémoire)

```python
def test_ingest_stores_valid_and_counts_skipped(fake_repo, sample_bytes):
    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, content=sample_bytes)))
    report = ingest(fake_repo, client, "https://exemple.test/flux.json")
    assert report.received == 53 and report.skipped >= 1
    assert report.stored == report.received - report.skipped == len(fake_repo.stored)

def test_http_error_raises_and_stores_nothing(fake_repo):
    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(503)))
    with pytest.raises(httpx.HTTPStatusError):
        ingest(fake_repo, client, "https://exemple.test/flux.json")
    assert fake_repo.stored == []

def test_non_json_body_raises(fake_repo):
    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, content=b"<html>")))
    with pytest.raises(ValueError):
        ingest(fake_repo, client, "https://exemple.test/flux.json")
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implémenter** `ingest` et le point d'entrée du module. Journaliser le rapport, jamais le contenu.
- [ ] **Step 4: Ajouter** au `docker-compose.yml` un service `ingest` qui relance la commande toutes les 600 secondes.
- [ ] **Step 5: Run** — Expected: PASS.
- [ ] **Step 6: Commit** `feat(server): import des prix toutes les 10 minutes`.

---

### Task 8: Distances et client Valhalla

**Files:**
- Create: `server/rodlesans/geo.py`, `server/rodlesans/routing.py`, `server/tests/test_geo.py`, `server/tests/test_routing.py`

**Interfaces:**
- Consumes: `LatLon`, `Settings.valhalla_url`, `Settings.valhalla_timeout_s`.
- Produces:
  - `geo.haversine_km(a: LatLon, b: LatLon) -> float`
  - `geo.decode_polyline6(encoded: str) -> list[LatLon]`
  - `geo.truncate_line(line: list[LatLon], max_km: float) -> list[LatLon]`
  - `Leg(km: float, minutes: float)`
  - `Route(leg: Leg, line: list[LatLon], approximate: bool)`
  - `Router` (Protocol) : `route(origin: LatLon, dest: LatLon) -> Route`, `legs_from(origin: LatLon, targets: list[LatLon]) -> list[Leg]`, `legs_to(sources: list[LatLon], dest: LatLon) -> list[Leg]`, attribut `approximate: bool`
  - `ValhallaRouter(client: httpx.Client, base_url: str, timeout_s: float)`
  - `CrowFlightRouter()` — distance à vol d'oiseau × 1,3, vitesse 60 km/h, `approximate=True`
  - `FallbackRouter(primary: Router, backup: Router)` — bascule sur `backup` si `primary` lève `httpx.HTTPError` ; `approximate` devient vrai dès la première bascule.

Valhalla : `POST /route` (`costing: "auto"`, lire `trip.summary.length` en km, `trip.summary.time` en secondes, `trip.legs[0].shape`) et `POST /sources_to_targets` (lire `distance` et `time` de chaque cellule).

- [ ] **Step 1: Write the failing tests**

```python
PARIS, LYON = LatLon(lat=48.8566, lon=2.3522), LatLon(lat=45.7640, lon=4.8357)

def test_haversine_paris_lyon():
    assert haversine_km(PARIS, LYON) == pytest.approx(392, abs=3)

def test_decode_polyline6_known_value():
    assert decode_polyline6("_izlhA~rlgdF") == [LatLon(lat=38.5, lon=-120.2)]

def test_truncate_line_cuts_at_distance():
    line = [LatLon(lat=48.0, lon=2.0), LatLon(lat=48.0, lon=3.0), LatLon(lat=48.0, lon=4.0)]
    cut = truncate_line(line, 100)
    assert cut[0] == line[0] and len(cut) == 3
    assert haversine_km(cut[0], cut[1]) + haversine_km(cut[1], cut[2]) == pytest.approx(100, abs=0.5)
    assert truncate_line(line, 10_000) == line

def test_valhalla_route_is_parsed():
    body = {"trip": {"summary": {"length": 465.2, "time": 16200}, "legs": [{"shape": "_izlhA~rlgdF"}]}}
    r = ValhallaRouter(mock_client(200, body), "http://v", 2.0).route(PARIS, LYON)
    assert r.leg == Leg(km=465.2, minutes=270.0) and r.approximate is False

def test_valhalla_matrix_is_parsed():
    body = {"sources_to_targets": [[{"distance": 3.2, "time": 300}, {"distance": 9.0, "time": 600}]]}
    legs = ValhallaRouter(mock_client(200, body), "http://v", 2.0).legs_from(PARIS, [LYON, LYON])
    assert legs == [Leg(km=3.2, minutes=5.0), Leg(km=9.0, minutes=10.0)]

def test_crow_flight_router_is_approximate():
    r = CrowFlightRouter().route(PARIS, LYON)
    assert r.approximate is True
    assert r.leg.km == pytest.approx(392 * 1.3, abs=5)
    assert r.line == [PARIS, LYON]

def test_fallback_switches_when_valhalla_fails():
    router = FallbackRouter(ValhallaRouter(mock_client(503, {}), "http://v", 2.0), CrowFlightRouter())
    assert router.route(PARIS, LYON).approximate is True
    assert router.approximate is True

def test_fallback_switches_on_timeout():
    router = FallbackRouter(ValhallaRouter(timeout_client(), "http://v", 2.0), CrowFlightRouter())
    assert len(router.legs_from(PARIS, [LYON])) == 1
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implémenter** `geo.py` puis `routing.py`.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat(server): distances, client Valhalla et repli`.

---

### Task 9: Assemblage des propositions

**Files:**
- Create: `server/rodlesans/proposals.py`, `server/tests/test_proposals.py`

**Interfaces:**
- Consumes: `compute_autonomy`, `rank`, `is_open_at`, `StationsRepo.near/along`, `Router`, `geo.truncate_line`.
- Produces:
  - `ProposalRequest(position: LatLon, destination: LatLon | None, vehicle: Vehicle, remaining: Remaining)`
  - `StationProposal(proposal: Proposal, station: Station, open_at_arrival: bool | None)`
  - `ProposalResult(proposals: list[StationProposal], autonomy: Autonomy, approximate: bool, reason: str | None)`
  - `build_proposals(req: ProposalRequest, repo, router: Router, now: datetime) -> ProposalResult`

Déroulé :
1. Calculer l'autonomie.
2. Sans destination : `repo.near(position, min(safe_range_km, 15), fuel)`. En mode `urgent` : rayon 15 km.
3. Avec destination : `router.route`, couper la ligne à `safe_range_km`, puis `repo.along` avec un couloir de 5, 10 puis 20 km jusqu'à obtenir 3 candidates.
4. Écarter les stations fermées à l'heure d'arrivée (`is_open_at(...) is False`). Garder les horaires inconnus.
5. Garder les 20 moins chères. Calculer `legs_from(position, …)` et, avec destination, `legs_to(…, destination)`.
6. Écarter celles dont la distance routière dépasse `safe_range_km` (sauf en mode `urgent`).
7. Détour = aller + retour − trajet direct, jamais négatif. Sans destination : détour = 0, `distance_km` = aller.
8. `rank(...)`, puis joindre la station.

Valeurs de `reason` quand la liste est vide : `"aucune_station_a_portee"`, `"aucune_station_ouverte"`.

- [ ] **Step 1: Write the failing tests** (dépôt et routeur factices en mémoire ; le routeur factice renvoie des distances à vol d'oiseau exactes)

```python
def test_three_proposals_ranked_by_real_cost(fake_repo_idf, crow_router):
    res = build_proposals(REQ_PARIS_LYON_HALF, fake_repo_idf, crow_router, NOW)
    assert 1 <= len(res.proposals) <= 3
    costs = [p.proposal.real_cost for p in res.proposals]
    assert costs == sorted(costs)

def test_no_proposal_is_out_of_range(fake_repo_idf, crow_router):
    res = build_proposals(REQ_PARIS_LYON_QUARTER, fake_repo_idf, crow_router, NOW)
    assert all(p.proposal.distance_km <= res.autonomy.safe_range_km for p in res.proposals)

def test_closed_station_is_dropped_unknown_hours_kept(repo_one_closed_one_unknown, crow_router):
    res = build_proposals(REQ_NEARBY, repo_one_closed_one_unknown, crow_router, NOW)
    assert [p.station.id for p in res.proposals] == [2]
    assert res.proposals[0].open_at_arrival is None

def test_corridor_widens_until_three_candidates(repo_stations_at_8_km, crow_router):
    res = build_proposals(REQ_PARIS_LYON_HALF, repo_stations_at_8_km, crow_router, NOW)
    assert len(res.proposals) == 3
    assert repo_stations_at_8_km.corridors_asked == [5, 10]

def test_empty_base_gives_reason_not_error(empty_repo, crow_router):
    res = build_proposals(REQ_PARIS_LYON_HALF, empty_repo, crow_router, NOW)
    assert res.proposals == [] and res.reason == "aucune_station_a_portee"

def test_urgent_mode_returns_nearest_even_if_beyond_margin(fake_repo_idf, crow_router):
    res = build_proposals(REQ_NEARBY_EMPTY_TANK, fake_repo_idf, crow_router, NOW)
    assert res.autonomy.urgent is True and len(res.proposals) >= 1
    d = [p.proposal.distance_km for p in res.proposals]
    assert d == sorted(d)

def test_approximate_flag_follows_router(fake_repo_idf, crow_router):
    assert build_proposals(REQ_NEARBY, fake_repo_idf, crow_router, NOW).approximate is True

def test_detour_is_never_negative(fake_repo_idf, crow_router):
    res = build_proposals(REQ_PARIS_LYON_HALF, fake_repo_idf, crow_router, NOW)
    assert all(p.proposal.detour_km >= 0 and p.proposal.detour_min >= 0 for p in res.proposals)
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implémenter** `build_proposals` selon le déroulé.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat(server): propositions de stations`.

---

### Task 10: Routes HTTP

**Files:**
- Modify: `server/rodlesans/api.py`
- Create: `server/tests/test_api.py`

**Interfaces:**
- Consumes: `build_proposals`, `StationsRepo`, `FallbackRouter`.
- Produces :
  - `GET /v1/health` → `{"status": "ok" | "degraded", "last_price_update": <ISO | null>, "feed_age_min": <int | null>}` ; `degraded` si le dernier prix a plus de 60 minutes ou si la base est vide.
  - `GET /v1/stations?lat=&lon=&radius_km=&fuel=` → `{"stations": [...], "data_source": "Prix des carburants - data.economie.gouv.fr", "data_date": <ISO>}` ; `radius_km` borné à 50.
  - `POST /v1/proposals` (corps = `ProposalRequest`) → `{"proposals": [...], "autonomy": {...}, "approximate": bool, "reason": str | null, "data_source": ..., "data_date": ...}`.
  - Dépendances remplaçables en test : `get_repo`, `get_router`, `get_now`.

- [ ] **Step 1: Write the failing tests**

```python
def test_proposals_endpoint_returns_ranked_stations(client):
    r = client.post("/v1/proposals", json=BODY_PARIS_LYON_HALF)
    assert r.status_code == 200
    body = r.json()
    assert len(body["proposals"]) <= 3
    assert body["data_source"].startswith("Prix des carburants")
    assert {"price", "price_age_h", "stale", "detour_min", "real_cost", "savings"} <= set(body["proposals"][0])

def test_empty_result_is_200_with_reason(client_empty_base):
    r = client_empty_base.post("/v1/proposals", json=BODY_PARIS_LYON_HALF)
    assert r.status_code == 200 and r.json()["reason"] == "aucune_station_a_portee"

def test_bad_input_is_422_not_500(client):
    bad = dict(BODY_PARIS_LYON_HALF, vehicle={"fuel": "KEROSENE", "tank_l": 50, "consumption_l_100km": 6})
    assert client.post("/v1/proposals", json=bad).status_code == 422
    assert client.post("/v1/proposals", json={"position": {"lat": 999, "lon": 2}}).status_code == 422

def test_stations_radius_is_capped(client):
    assert client.get("/v1/stations", params={"lat": 48.8, "lon": 2.6, "radius_km": 500, "fuel": "E10"}).status_code == 422

def test_health_is_degraded_when_feed_is_old(client_feed_3h_old):
    body = client_feed_3h_old.get("/v1/health").json()
    assert body["status"] == "degraded" and body["feed_age_min"] >= 180

def test_position_is_not_logged(client, caplog):
    client.post("/v1/proposals", json=BODY_PARIS_LYON_HALF)
    assert "48.8566" not in caplog.text
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implémenter** les routes. `LatLon` valide `-90 ≤ lat ≤ 90` et `-180 ≤ lon ≤ 180` (modifier `models.py`). Désactiver le journal d'accès d'uvicorn pour les paramètres de requête.
- [ ] **Step 4: Run** `pytest -v` (toute la suite) — Expected: PASS.
- [ ] **Step 5: Commit** `feat(server): routes stations, propositions et santé`.

---

### Task 11: Mise en service et trajet de validation

**Files:**
- Create: `server/Dockerfile`, `scripts/trajet_test.py`, `server/README.md`
- Modify: `docker-compose.yml`, `README.md`

**Interfaces:**
- Consumes: l'API de la Task 10.
- Produces : `python scripts/trajet_test.py --url <base>` (code de sortie 0 si les quatre contrôles passent).

- [ ] **Step 1: Écrire `scripts/trajet_test.py`.** Il appelle `POST /v1/proposals` pour Roissy-en-Brie (48.7906, 2.6519) → Lyon (45.7640, 4.8357), voiture E10 de 50 L à 6 L/100 km, jauge `QUARTER`, et vérifie :
  1. au moins une proposition ;
  2. chaque `distance_km` ≤ `autonomy.safe_range_km` ;
  3. pour chaque proposition, `abs(real_cost − (price × liters_to_fill + detour_km × 0.06 × price)) ≤ 0.10` ;
  4. aucune proposition avec le carburant en rupture (contrôle croisé par `GET /v1/stations`).
- [ ] **Step 2: Écrire le `Dockerfile`** (image `python:3.12-slim`, utilisateur non root, lancement par `uvicorn rodlesans.api:app`) et ajouter le service `api` au `docker-compose.yml`.
- [ ] **Step 3: Run** `docker compose up -d && python -m rodlesans.feed.ingest && python scripts/trajet_test.py --url http://localhost:8000` — Expected: `4/4 contrôles réussis`.
- [ ] **Step 4: Mesurer** le temps de réponse de dix appels : chacun sous 3 secondes. Noter le résultat dans `server/README.md`.
- [ ] **Step 5: Écrire `server/README.md`** : lancement local, variables d'environnement, commande d'import, limites connues.
- [ ] **Step 6: Commit** `feat(server): image Docker et trajet de validation`.

---

## Hors de ce plan

- **Choix de l'hébergeur et mise en ligne.** Valhalla pour la France entière demande plusieurs gigaoctets de mémoire pour construire ses tuiles : à décider après mesure (construire les tuiles sur le PC puis les envoyer, ou prendre un serveur plus gros).
- **Enseignes des stations** (OpenStreetMap) : utile à l'affichage, à traiter avec le plan de l'application.
- **Isochrone « jusqu'où je peux aller »** et **plan de pleins sur longs trajets** (§ 6.1) : après la première version utilisable.
- **Couverture de La Réunion** : à vérifier sur l'échantillon de la Task 5.
