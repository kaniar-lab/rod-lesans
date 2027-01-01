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

Champ facultatif : `"time_value_eur_per_hour": 12` pour tenir compte du temps de détour.

`remaining` accepte trois formes : `{"kind": "km", "value": 150}`, `{"kind": "minutes", "value": 90}`, ou une jauge parmi `FULL`, `THREE_QUARTERS`, `HALF`, `QUARTER`, `RESERVE`.

## Réglages

| Variable | Rôle | Valeur par défaut |
|---|---|---|
| `RODLESANS_DATABASE_URL` | Base PostgreSQL | `postgresql://rodlesans:rodlesans@localhost:5432/rodlesans` |
| `RODLESANS_VALHALLA_URL` | Serveur d'itinéraires | `http://localhost:8002` |
| `RODLESANS_VALHALLA_TIMEOUT_S` | Délai d'un appel à Valhalla | `2.0` |
| `RODLESANS_VALHALLA_BUDGET_S` | Temps total accordé à Valhalla par requête, avant repli | `2.5` |
| `RODLESANS_FEED_URL` | Flux officiel des prix | jeu de données de data.economie.gouv.fr |

## Règles de calcul

- **Autonomie** : à la jauge, on calcule sur le bas de la fourchette. On retire ensuite une marge de 15 %, avec un minimum de 30 km.
- **Recherche** : couloir de 5 km autour du trajet atteignable, élargi à 10 puis 20 km s'il y a moins de trois stations. Sans destination : 15 km autour de la voiture.
- **Distance jusqu'à une station** : elle suit le trajet, puis le quitte pour rejoindre la station.
- **Détour** : il se mesure localement. Entre un point du trajet 15 km avant la station et un point 15 km après, on compare le passage par la station au trajet direct, en kilomètres et en minutes. Les minutes suivent la vraie vitesse de cette partie du trajet (ville ou autoroute).
- **Coût réel** : prix × litres à mettre + litres du détour × prix.
- **Économie** : écart avec la première station sur la route, celle où l'on se serait arrêté sans y réfléchir. C'est la plus proche parmi celles qui demandent moins de 3 km de détour.
- **Temps de détour (option)** : par défaut, seul l'argent compte. Si la demande donne `time_value_eur_per_hour` (ce que vaut une heure du conducteur, de 0 à 100 €), chaque minute de détour pèse dans le classement. Le coût réel et l'économie affichés ne changent pas ; `time_cost` indique la valeur du temps de détour.
- **Prix anciens** : au-delà de 3 jours, le prix est signalé et pénalisé de 2 % au classement.
- **Mode urgent** : sous 5 km d'autonomie sûre, on propose les stations les plus proches, sans regarder le prix.
- **Stations écartées** : en rupture, hors de portée, ou fermées à l'heure d'arrivée. Des horaires inconnus ne font pas écarter une station.

## Vie privée

- La position voyage dans le corps des requêtes, jamais dans l'adresse. Un test l'impose.
- Le serveur n'écrit la position ni en base ni dans ses journaux. Le journal d'accès est coupé.

## Calcul d'itinéraire

Le serveur ne demande à Valhalla que deux choses : l'itinéraire principal, puis de courts trajets locaux (autour de la voiture, ou d'un point du trajet à un autre en passant par une station). Valhalla refuse en effet les calculs groupés entre points éloignés : 150 km sur le serveur public, 400 km par défaut.

Sur un trajet, seules les six meilleures stations d'après une première estimation sont affinées par Valhalla, en parallèle. Si Valhalla ne répond pas, répond mal, ou dépasse son budget de temps, le serveur termine avec des distances à vol d'oiseau × 1,3 et l'indique par `approximate: true`.

## Mesures

Trajet de validation Roissy-en-Brie → Lyon (E10, 50 L, 6 L/100 km, un quart de réservoir), le 31 décembre 2026, sur les 9 846 stations du flux national.

Avec un vrai Valhalla (serveur public de démonstration d'OpenStreetMap), lancé trois fois sur GitHub :

- tous les contrôles réussis, distances exactes ;
- trois stations proposées : Pontault-Combault (4,3 km et 12,5 min de détour), Lésigny (0 km, 5 min), Roissy-en-Brie (0,2 km, 0,6 min) ;
- un second appel dans la foulée a pris 2,5 s : le serveur public ralentit les rafales, le budget de temps a joué et la réponse est restée sous les 3 secondes.

Sans Valhalla, sur une base locale :

- réponse la plus lente : 0,02 s sur 10 appels ;
- import complet du flux : 2 s.

Pour relancer la validation : onglet Actions de GitHub, tâche « Validation ».

## Limites connues

- **Notre propre Valhalla n'a jamais tourné.** Le serveur a été validé contre le serveur public de démonstration, qui n'est pas fait pour un usage régulier. Le service `valhalla` de Docker Compose n'a pas encore été lancé.
- **La Réunion et les autres DOM ne sont pas dans le flux officiel** (0 station au 31 décembre 2026).
- **Les dates du flux** sont étiquetées UTC mais sont en heure de Paris. Le serveur les lit comme telles.
- **Une connexion à la base par requête** : suffisant pour démarrer, à remplacer par un groupe de connexions si le trafic monte.
- **Enseignes des stations** : absentes du flux, à ajouter depuis OpenStreetMap.
