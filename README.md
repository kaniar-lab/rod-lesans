# Rod Lésans

*« Rod lésans » : « cherche l'essence » en créole réunionnais.*

Trouver le carburant au meilleur **coût réel** sur son trajet, selon sa voiture et ce qu'il reste dans le réservoir.

Un projet [kaniar-lab](https://github.com/kaniar-lab) — *Kod an kaniar, partaz an dalon.*

## Ce que fera l'application

- **Autonomie simple** : en km, en temps, ou à la jauge (« un quart »).
- **Coût réel** : prix du plein + carburant du détour.
- **Trois propositions** au plus, puis ouverture dans Google Maps, Waze ou Plans.
- **Android, iPhone, Android Auto et CarPlay**, par étapes.

## État du projet

Le serveur de l'étape 1 fonctionne. L'application n'existe pas encore.

| Étape | Contenu | État |
|---|---|---|
| 1 | Stations, autonomie, coût réel, ouverture dans Maps / Waze / Plans | Serveur fait, application à construire |
| 2 | Guidage maison, trafic, alertes | Exploré |
| 3 | Android Auto | Plus tard |
| 4 | iPhone | Plus tard |
| 5 | CarPlay | Plus tard |

- [Cahier des charges](docs/cahier-des-charges.md)
- [Serveur : lancement et fonctionnement](server/README.md)
- [Règles de travail](CONTRIBUTING.md)

## Technique

| Brique | Choix |
|---|---|
| Application | Flutter |
| Carte | MapLibre |
| Serveur | FastAPI (Python) |
| Base | PostgreSQL + PostGIS |
| Itinéraires | Valhalla |

## Données

- Prix des carburants : flux officiel de l'État (Licence Ouverte).
- Routes et enseignes : © les contributeurs d'OpenStreetMap (ODbL).

## Licence

[GPL v3](LICENSE).
