# Règles de travail

## Branches

- `main` est protégée : personne n'y pousse directement.
- Tout le travail arrive sur `dev`, par des branches courtes (`feat/...`, `fix/...`, `docs/...`) fusionnées dans `dev` par demande de fusion.
- `main` ne reçoit que des demandes de fusion venant de `dev`. Une vérification automatique refuse les autres.

```
feat/ma-tache  ──▶  dev  ──▶  main
```

## Tests

- Les tests unitaires tournent automatiquement après chaque envoi de commit, sur toutes les branches.
- Une demande de fusion ne passe pas tant que les tests sont rouges.
- Un test qui échoue se corrige à la cause. On ne le désactive pas et on ne le saute pas.
- Tout nouveau code arrive avec ses tests.

## Bugs

Pour chaque bug recensé :

1. Écrire d'abord un test qui reproduit le bug, et le voir échouer.
2. Corriger.
3. Voir le test passer, et le garder pour toujours dans la suite.

## Lancer les tests chez soi

```bash
cd server
pip install -e ".[dev]"
ruff check .
pytest -m "not integration"      # tests unitaires
docker compose up -d db && pytest -m integration   # tests avec la base
```
