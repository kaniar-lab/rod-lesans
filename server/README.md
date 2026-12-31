# Serveur Rod Lésans

À partir d'une position, d'une voiture et d'une autonomie, le serveur renvoie au plus trois stations classées par **coût réel** : prix du plein + carburant du détour.

## Lancer en local

Avec Docker :

```bash
docker compose up -d          # base, import des prix, serveur, Valhalla
python scripts/trajet_test.py --url http://localhost:8000
```

Sans Docker (il faut un PostgreSQL 16 avec PostGIS) :

```bash
cd server
pip install -e ".[dev]"
python -m rodlesans.feed.ingest                 # un import des prix
uvicorn rodlesans.api:app --no-access-log       # le serveur, sur le port 8000
```

## Routes

| Route | Rôle |
|---|---|
| `POST /v1/proposals` | Au plus trois stations classées par coût réel |
| `POST /v1/stations/nearby` | Stations autour d'un point, les moins chères d'abord |
| `GET /v1/health` | `ok`, ou `degraded` si aucun import n'a abouti depuis une heure |

La documentation interactive est sur `/docs`.

Exemple de demande :

```json
{
  "position": {"lat": 48.7906, "lon": 2.6519},
  "destination": {"lat": 45.7640, "lon": 4.8357},
  "vehicle": {"fuel": "E10", "tank_l": 50, "consumption_l_100km": 6},
  "remaining": {"kind": "gauge", "value": "QUARTER"}
}
```

`remaining` accepte trois formes : `{"kind": "km", "value": 150}`, `{"kind": "minutes", "value": 90}`, ou une jauge parmi `FULL`, `THREE_QUARTERS`, `HALF`, `QUARTER`, `RESERVE`.

## Réglages

| Variable | Rôle | Valeur par défaut |
|---|---|---|
| `RODLESANS_DATABASE_URL` | Base PostgreSQL | `postgresql://rodlesans:rodlesans@localhost:5432/rodlesans` |
| `RODLESANS_VALHALLA_URL` | Serveur d'itinéraires | `http://localhost:8002` |
| `RODLESANS_VALHALLA_TIMEOUT_S` | Délai avant repli | `2.0` |
| `RODLESANS_FEED_URL` | Flux officiel des prix | jeu de données de data.economie.gouv.fr |

## Règles de calcul

- **Autonomie** : à la jauge, on calcule sur le bas de la fourchette. On retire ensuite une marge de 15 %, avec un minimum de 30 km.
- **Recherche** : couloir de 5 km autour du trajet atteignable, élargi à 10 puis 20 km s'il y a moins de trois stations. Sans destination : 15 km autour de la voiture.
- **Coût réel** : prix × litres à mettre + litres du détour × prix.
- **Économie** : écart avec la station au plus petit détour, celle où l'on se serait arrêté sans y réfléchir.
- **Prix anciens** : au-delà de 3 jours, le prix est signalé et pénalisé de 2 % au classement.
- **Mode urgent** : sous 5 km d'autonomie sûre, on propose les stations les plus proches, sans regarder le prix.
- **Stations écartées** : en rupture, hors de portée, ou fermées à l'heure d'arrivée. Des horaires inconnus ne font pas écarter une station.

## Vie privée

- La position voyage dans le corps des requêtes, jamais dans l'adresse. Un test l'impose.
- Le serveur n'écrit la position ni en base ni dans ses journaux. Le journal d'accès est coupé.

## Mesures

Trajet de validation Roissy-en-Brie → Lyon (E10, 50 L, 6 L/100 km, un quart de réservoir), le 31 décembre 2026, sur les 9 846 stations du flux national :

- 4 contrôles sur 4 réussis ;
- réponse la plus lente : 0,02 s sur 10 appels ;
- import complet du flux : 2 s.

Ces mesures ont été faites sans Valhalla, donc avec des distances approximatives.

## Limites connues

- **Valhalla n'a pas encore été essayé en vrai.** Les appels sont testés contre des réponses simulées. Sans Valhalla, le serveur répond quand même, avec des distances à vol d'oiseau × 1,3 et `approximate: true`.
- **La Réunion et les autres DOM ne sont pas dans le flux officiel** (0 station au 31 décembre 2026).
- **Les dates du flux** sont étiquetées UTC mais sont en heure de Paris. Le serveur les lit comme telles.
- **Une connexion à la base par requête** : suffisant pour démarrer, à remplacer par un groupe de connexions si le trafic monte.
- **Enseignes des stations** : absentes du flux, à ajouter depuis OpenStreetMap.
