# ADR 0011 — Intégration continue, publication et contrôle nocturne des deltas

- **Statut** : accepté
- **Date** : 2026-11-29
- **Précise** : ADR 0007 (image de production et procédure airgap)

## Contexte
Le dépôt va devenir public. Il faut vérifier chaque contribution, publier les versions sous une forme
installable hors ligne, et apprendre au plus tôt que la DILA a changé le format de ses archives,
avant qu'un import réel n'échoue chez un utilisateur airgappé.

## Décision
- **GitHub Actions**, sur l'hébergement actuel du dépôt. Actions tierces réduites à `actions/checkout`,
  épinglée par SHA de commit ; le reste est fait avec `docker`, `docker compose` et `gh`, présents sur les runners.
- **Mêmes commandes qu'en local** : linter et tests tournent dans l'image `dev` (`docker compose run --rm dev …`,
  sans réseau). Python n'est jamais installé sur le runner.
- **Linter : ruff**, figé dans `requirements-dev.txt`, configuré dans `pyproject.toml` (120 colonnes, règles par défaut
  sauf le tri des imports, qui éclaterait les imports groupés du dépôt).
- **Chaque PR et chaque push sur `main`** (`ci.yml`) : ruff, pytest, puis `scripts/airgap-test.sh` (procédure airgap complète
  sur les fixtures, sans réseau).
- **Chaque version** (`release.yml`, tag `vX.Y.Z`) : le tag doit égaler `pyproject.toml` et `__version__` ; après la CI,
  `scripts/airgap-export.sh` produit le kit, l'image est poussée sur GHCR (`ghcr.io/<propriétaire>/legiclone:<version>` et `latest`)
  et le kit (`docker save`, `compose.yaml`, `INSTALL.md`, `SHA256SUMS`) est joint à la release GitHub.
- **Chaque nuit** (`nightly.yml`) : `python -m legiclone.deltacheck` télécharge le dernier delta de chaque fonds (seule étape
  avec réseau, hors de l'application), puis l'importe **sans réseau** sur l'archive globale des fixtures.
  Échec si l'import échoue ou n'atteint pas la date du delta. Les chemins XML du delta absents des fixtures sont signalés
  en avertissement dans le résumé du job : premier signe d'un changement de format, ou d'une fixture à compléter.

## Alternatives écartées
- **Python installé sur le runner** (`setup-python`) : plus rapide, mais diverge de l'environnement figé de l'image `dev`.
- **Import nocturne d'une archive globale réelle** : plusieurs Go par fonds et des heures de traitement chaque nuit ;
  le delta suffit à exercer le format courant.
- **Docker Hub** : un compte et un secret de plus ; GHCR utilise le jeton du workflow.

## Conséquences
- La CI n'a besoin d'aucun secret : `GITHUB_TOKEN` suffit pour GHCR et la release.
- Le paquet GHCR est privé à sa création : le rendre public une fois, à la main.
- GitHub suspend les workflows planifiés d'un dépôt public sans activité depuis 60 jours : le contrôle nocturne
  est alors à réactiver depuis l'onglet Actions.
- Le kit de la release et celui de `scripts/airgap-export.sh` sont identiques : `docs/INSTALL.md` vaut pour les deux.
