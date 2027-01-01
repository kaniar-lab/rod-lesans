# Cahier des charges — Rod Lésans

*« Rod lésans » : « cherche l'essence » en créole réunionnais.*

| | |
|---|---|
| Organisation | kaniar-lab |
| Version | 1.0 (validé le 31 décembre 2026) |
| Date | 31 décembre 2026 |
| Emplacement prévu | `docs/cahier-des-charges.md` |

Les seuils chiffrés de ce document sont des valeurs de départ, à régler pendant les tests sur route.

---

## 1. Objectif

Aider un conducteur à faire le plein au meilleur **coût réel** sur son trajet, en tenant compte de sa voiture et de ce qu'il lui reste dans le réservoir. À terme, l'application devient un GPS complet : guidage, mise à jour du trajet en direct, trafic et alertes routières.

**Ce qui la distingue de l'existant** (Waze, Carbu Plus, CarbuFlash, Plein, Gasoil Now) : la réunion de trois choses qu'aucune ne propose ensemble.

1. Une autonomie saisie simplement, même de façon approximative (« un quart »).
2. Un classement par coût réel : plein + carburant du détour.
3. Une présence sur Android, iPhone, Android Auto et CarPlay, à la patte graphique kaniar-lab.

**Ce que le projet n'est pas** : un concurrent de Waze sur le trafic, ni un projet commercial. C'est un logiciel fait pour le plaisir et partagé.

## 2. Étapes

| Étape | Contenu | État |
|---|---|---|
| **1. Stations** | Recherche, autonomie, coût réel, ouverture dans Maps / Waze / Plans | **À détailler et construire maintenant** |
| 2. Guidage maison | Voix, recalcul, station en étape, trafic, alertes | Algorithmes explorés ici (§ 6) |
| 3. Android Auto | Écran voiture, en catégorie navigation | Plus tard |
| 4. iPhone | Publication sur l'App Store | Plus tard |
| 5. CarPlay | Autorisation Apple à obtenir | Plus tard |

Chaque étape doit laisser une application utile à elle seule.

## 3. Parcours de l'étape 1

1. **Ma voiture** (une fois) : carburant, taille du réservoir, consommation moyenne.
2. **Mon trajet** : destination, ou simplement « autour de moi ».
3. **Ce qu'il me reste** : en km, en temps, ou à la jauge (plein, ¾, ½, ¼, réserve).
4. **Trois propositions** classées par coût réel, avec pour chacune : prix, détour en minutes, économie en euros, âge du prix.
5. **Un bouton** ouvre Google Maps, Waze ou Plans.

## 4. Exigences de l'étape 1

### 4.1 Fonctions

| N° | Exigence |
|---|---|
| F1 | Enregistrer une ou plusieurs voitures (carburant, réservoir, consommation). |
| F2 | Saisir l'autonomie de trois façons : km, temps de route, jauge approximative. |
| F3 | Afficher les stations sur une carte et en liste, autour de soi ou le long d'un trajet. |
| F4 | Écarter les stations hors de portée, en rupture du carburant voulu, ou fermées à l'heure d'arrivée estimée. |
| F5 | Classer par coût réel (§ 6.1) et proposer trois choix au plus. |
| F6 | Afficher l'âge de chaque prix et signaler un prix ancien. |
| F7 | Ouvrir la station dans Google Maps (avec la destination finale en suite), Waze ou Plans. |
| F8 | Après un passage par Waze, proposer « Reprendre le trajet ». |
| F9 | Thème clair et sombre, patte graphique kaniar-lab (§ 9). |
| F10 | Afficher la source et la date des données. |

### 4.2 Qualité

- **Rapidité** : propositions affichées en moins de 3 secondes avec une bonne connexion.
- **Connexion faible** : les derniers prix consultés restent visibles, avec leur date.
- **Vie privée** : pas de compte obligatoire. La position n'est ni stockée ni revendue. Aucune publicité.
- **Sécurité au volant** : gros boutons, trois choix au plus, aucune saisie de texte en roulant.
- **Couverture** : France métropolitaine. La Réunion et les autres DOM selon les données disponibles (à vérifier).

### 4.3 Critères de validation

- Sur un trajet test Roissy-en-Brie → Lyon avec ¼ de réservoir, aucune station proposée n'est hors de portée.
- Le coût réel affiché correspond au calcul manuel à 0,10 € près.
- Le bouton ouvre la bonne station dans chacune des trois applications, sur Android.
- Une station en rupture du carburant choisi n'apparaît jamais dans les propositions.

## 5. Architecture

| Brique | Choix | Rôle |
|---|---|---|
| Application | Flutter | Android et iPhone avec un seul code |
| Carte | MapLibre | Fond de carte à nos couleurs |
| Serveur | FastAPI (Python) | Prix, calculs, classement |
| Base | PostgreSQL + PostGIS | Stations et recherches géographiques |
| Itinéraires | Valhalla | Trajets, détours, portée |
| Écran voiture | Code natif (Kotlin, Swift) | Android Auto et CarPlay |

Le serveur récupère le flux officiel des prix toutes les 10 minutes et garde l'historique.

**Approches écartées** : Kotlin natif (pas d'iPhone), PWA (pas d'écran voiture), Kotlin Multiplatform (plus de travail côté iPhone).

## 6. Algorithmes explorés

### 6.1 Carburant (étape 1)

| Besoin | Méthode | Remarque |
|---|---|---|
| Autonomie | litres restants ÷ consommation × 100 | La jauge approximative donne une fourchette : on calcule sur le bas de la fourchette. |
| Marge de sécurité | On retire 15 % de l'autonomie, avec un minimum de 30 km | Réglable par l'utilisateur. |
| Stations candidates | Couloir autour du trajet (PostGIS), limité à la partie atteignable | Couloir de 5 km au départ, élargi si rien n'est trouvé. |
| Détour | Mesuré localement : entre un point du trajet 15 km avant la station et un point 15 km après, on compare le passage par la station au trajet direct | Valhalla refuse les calculs groupés entre points éloignés ; seules les 6 meilleures stations estimées sont affinées. |
| Coût réel | prix × litres à mettre + litres du détour × prix | Option : ajouter une valeur du temps par minute de détour. |
| Économie | coût à la première station sur la route − coût à la station proposée | La première station sur la route est la plus proche parmi celles à moins de 3 km de détour. |
| Fraîcheur | Un prix de plus de 3 jours est signalé et pénalisé | L'âge est toujours affiché. |
| Portée visible | Isochrone de Valhalla : la zone atteignable dessinée sur la carte | Répond à « jusqu'où je peux aller ? ». |
| Longs trajets | « Problème de la station-service » (Khuller, Malekian, Mestre) : où s'arrêter et combien mettre | Règle clé : si une station moins chère est atteignable, mettre juste assez pour l'atteindre ; sinon faire le plein. Se résout vite sur un trajet fixé. |

### 6.2 Calcul d'itinéraire (étape 2)

| Famille | Principe | Verdict |
|---|---|---|
| Dijkstra, A* | Exploration du réseau de proche en proche | Base de tout, trop lent seul à l'échelle d'un pays. |
| A* bidirectionnel sur graphe hiérarchique (Valhalla) | Recherche depuis les deux bouts, grandes routes privilégiées de loin | **Retenu** : les coûts se changent à la volée, donc trafic et préférences sont faciles à intégrer. |
| Hiérarchies de contraction (OSRM) | Raccourcis précalculés | Très rapide, mais les temps sont figés : mal adapté au trafic en direct. |
| Découpage multi-niveaux (CRP / MLD) | Carte découpée en cellules, recalcul partiel rapide | Bonne alternative si Valhalla devient trop lent. |

Compléments : itinéraires alternatifs (deux ou trois choix au départ), profils (éviter péages ou autoroutes), temps de trajet selon l'heure grâce aux vitesses habituelles par créneau.

### 6.3 Mise à jour en temps réel (étape 2)

| Besoin | Méthode |
|---|---|
| Savoir sur quelle route on est | Recalage de la position sur le tracé, avec le cap et la vitesse. Lissage du GPS par filtre de Kalman. Côté serveur : modèle de Markov caché (Newson et Krumm), disponible dans Valhalla (Meili). |
| Tunnels, GPS perdu | Estimation à l'aveugle : on prolonge à la dernière vitesse connue le long du tracé. |
| Détecter une sortie de route | Plus de 40 m du tracé pendant 5 secondes, ou cap incompatible. Deux seuils (sortie / retour) pour éviter les allers-retours. |
| Recalcul | Immédiat en cas de sortie de route. |
| Meilleur trajet en cours de route | Vérification toutes les 3 minutes, ou dès qu'une alerte touche le tracé. Proposé seulement si le gain dépasse 5 minutes ou 10 %. |
| Heure d'arrivée | Recalculée avec les vitesses du moment, puis lissée pour ne pas sauter. |
| Recevoir les nouveautés | L'application s'abonne aux zones traversées. Le serveur pousse les alertes (WebSocket ou SSE) au lieu d'être interrogé en boucle. |
| Station en cours de route | Quand l'autonomie passe sous un seuil, proposition vocale : « Station à 2 minutes de détour, 4 € d'économie. L'ajouter ? » |

### 6.4 Trafic (étape 2)

| Source | Ce qu'elle apporte | Limite |
|---|---|---|
| Bison Futé / DIR (données ouvertes, format DATEX II) | Accidents, bouchons, chantiers, fermetures. Vitesses et débits toutes les 6 minutes. | Routes nationales non concédées seulement. Ni autoroutes à péage, ni rues. |
| TomTom ou HERE | Trafic complet | Gratuit jusqu'à un quota, payant ensuite. |
| Nos propres utilisateurs | Vitesse réelle mesurée, anonymisée | Inutilisable sans beaucoup d'utilisateurs. |
| Vitesses habituelles | Bouchons récurrents par créneau horaire | À construire avec le temps. |

**Traitement** :
1. Rattacher chaque information à un tronçon de notre carte (recalage géographique).
2. Injecter les vitesses dans Valhalla, qui accepte du trafic en direct et des vitesses habituelles.
3. Mélanger : vitesses en direct pour la partie proche, vitesses habituelles pour la partie lointaine.
4. Détecter un bouchon : vitesse sous 50 % de la vitesse normale pendant plusieurs minutes.

### 6.5 Alertes des conducteurs, façon Waze (étape 2)

**Types** : accident, bouchon, objet sur la voie, véhicule arrêté, travaux, route fermée, météo (brouillard, chaussée glissante), zone de danger.

| Besoin | Méthode |
|---|---|
| Fiabilité d'une alerte | Score : nombre de confirmations × réputation des auteurs, qui baisse avec le temps. |
| Durée de vie | Selon le type : 30 minutes pour un objet, plusieurs jours pour des travaux. |
| Confirmation | Question simple aux conducteurs qui passent : « Toujours là ? » Un « non » raccourcit la durée de vie. |
| Doublons | Regroupement des alertes de même type, proches dans l'espace et le temps, sur le même sens de circulation. |
| Sens de circulation | L'alerte est attachée au tronçon et à son sens, pas à un simple point. |
| Abus | Limite par utilisateur, obligation d'être sur place, réputation. |
| Détection automatique | Un ralentissement brutal de plusieurs conducteurs crée une alerte « bouchon » sans action de leur part. |
| En un geste | Un bouton, quatre gros pictogrammes, ou la voix. |

### 6.6 Confort de navigation (étape 2)

- Consignes vocales en français, annoncées plus tôt à grande vitesse.
- Carte orientée dans le sens de la marche, zoom automatique à l'approche d'une manœuvre.
- Thème jour / nuit automatique.
- Une seule information à la fois ; les propositions disparaissent seules sans réponse.
- Limitation de vitesse affichée (donnée OpenStreetMap).
- Trajet préchargé pour continuer sans réseau.

## 7. Données et licences

| Donnée | Source | Licence | Obligation |
|---|---|---|---|
| Prix, ruptures, horaires | Flux officiel « Prix des carburants » (10 min) | Licence Ouverte | Citer la source et la date |
| Enseignes, routes, limitations | OpenStreetMap | ODbL | Créditer ; partager la base si elle est enrichie et publiée |
| Adresses | Base Adresse Nationale | Licence Ouverte | Citer la source |
| Trafic et événements | Bison Futé / point d'accès national | Licence ouverte ou licence « action b » selon les données | Lire la licence « action b » avant usage |
| Radars fixes | Jeu de données sur data.gouv.fr | Licence Ouverte | Voir § 8 : jamais affichés comme tels |

Ne pas aspirer le site prix-carburants.gouv.fr ni les données de Waze ou de Google.

## 8. Cadre légal

Ce chapitre n'est pas un avis juridique. Il liste les points à faire vérifier avant publication.

| Sujet | Règle | Conséquence pour l'application |
|---|---|---|
| **Radars** | Les avertisseurs de radars sont interdits en France depuis 2012. Seules des « zones de danger » peuvent être signalées. | Aucun radar affiché à son emplacement exact. Uniquement des zones de danger, dont la longueur réglementaire est à confirmer. |
| **Contrôles routiers** | Le préfet peut interdire de rediffuser les signalements autour de certains contrôles (alcool, stupéfiants : 2 h ; autres : 12 h). Les contrôles de vitesse ne sont pas concernés. L'amende vise l'éditeur. | Prévoir dès la conception un mécanisme de « zone masquée », et se renseigner sur la façon dont un petit éditeur reçoit ces demandes. |
| **Brevets** | Un brevet américain couvre le calcul du coût du détour. Pas d'équivalent européen trouvé. | Diffusion limitée à la France au départ. Autres brevets voisins non vérifiés. |
| **Nom et marques** | Noms proches d'applis existantes à éviter. Pas de logos d'enseignes, de Waze ou de Google. | Vérifier le nom à l'INPI et sur les stores. |
| **Données personnelles** | La position est une donnée personnelle (RGPD). | Rien de stocké sans nécessité ; anonymisation ; mentions claires. |
| **Téléphone au volant** | Tenir son téléphone en conduisant est interdit. | Interface pensée pour un téléphone sur support ou pour l'écran de la voiture. |

## 9. Design

- **Téléphone** : patte graphique de Véy out kouran. Blanc ocré, encre et vert, panneaux de bois, boutons « bout peint », relief léger, transitions par section, thèmes clair et sombre. Aucun effet de particules.
- **Android Auto** : logo, pictogrammes et deux couleurs d'accent (encre et vert). La mise en page est imposée par Google.
- **CarPlay** : logo et pictogrammes, dans les modèles d'écran d'Apple.
- **Pictogrammes** partout où ils remplacent du texte.

## 10. Risques

| Risque | Réponse |
|---|---|
| Trafic moins bon que Waze | Assumé. Maps et Waze restent proposés en un bouton. |
| Module de guidage Flutter encore jeune | Essai sur route avant de s'engager ; Ferrostar en solution de repli. |
| Refus de Google ou d'Apple pour l'écran voiture | L'application téléphone reste complète sans eux. |
| Coût du serveur et des données de trafic | Démarrer avec les seules données ouvertes. |
| Prix faux ou anciens | Âge affiché, pénalité, lien de signalement vers le site officiel. |
| Mac nécessaire pour l'iPhone | Location d'un Mac dans le cloud à l'étape 4. |

## 11. Questions ouvertes

1. **Nom** : « Rod Lésans » retenu le 31 décembre 2026. Reste à le vérifier à l'INPI et sur les stores.
2. **Licence** : GPL v3, décidé le 31 décembre 2026.
3. **Hébergement** : petit hébergeur, décidé le 31 décembre 2026. Fournisseur à choisir.
4. **La Réunion** : les prix y sont-ils dans le flux officiel, et quel intérêt si les prix sont encadrés ?
5. **Valeur du temps** : en option, décidé le 1er janvier 2027. Par défaut seul l'argent compte ; le conducteur peut activer la prise en compte du temps de détour. L'option doit rester discrète.

## 12. Sources

- Prix des carburants, flux instantané : https://www.data.gouv.fr/datasets/prix-des-carburants-en-france-flux-instantane-v2-amelioree
- Trafic du réseau routier national : https://www.data.gouv.fr/datasets/626113a9e7a3010e25422e7f
- Événements routiers : https://www.data.gouv.fr/datasets/62558686864eeafd3af07eac
- Bison Futé, point d'accès national : https://www.bison-fute.gouv.fr/directive-sti,id_sous_rubrique10402.html
- Radars fixes : https://www.data.gouv.fr/datasets/liste-des-radars-fixes-en-france/
- Valhalla, trafic : https://valhalla.github.io/valhalla/mjolnir/historical_traffic
- Liens Waze : https://developers.google.com/waze/deeplinks
- Liens Google Maps : https://developers.google.com/maps/documentation/urls/get-started
- Qualité des applis voiture (Google) : https://developer.android.com/docs/quality-guidelines/car-app-quality
- CarPlay, catégorie carburant : https://developer.apple.com/documentation/carplay/fueling
- Problème de la station-service : https://www.cs.umd.edu/projects/gas/
- Avertisseurs de radars (décret 2012-3) : https://www.largus.fr/actualite-automobile/radars-le-decret-sur-les-avertisseurs-enfin-publie-1329377.html
- Signalement des contrôles (article L130-11) : https://www.service-public.fr/particuliers/actualites/A14846
- Brevet US 9494445 : https://patents.google.com/patent/US9494445
- Plein (code MIT) : https://github.com/aslafy-z/plein
