# LegiClone — miroir hors ligne de Légifrance

Miroir local des fonds open data de la DILA (LEGI, JORF, CASS, JADE, CONSTIT ; LEGI d'abord), déployable en environnement airgappé via Docker.
Deux interfaces : web (humains), API REST + serveur MCP (IA). Feuille de route : `docs/ROADMAP.md`.

## Principes non négociables
- Aucun appel réseau à l'exécution : pas de CDN, de polices distantes, de télémétrie ni de téléchargement au démarrage.
- Le corpus n'est jamais dans git. Code et données évoluent séparément.
- Toute réponse (web, API, MCP) indique la source DILA et la date du corpus.
- Tout résultat porte l'identifiant DILA (`LEGIARTI…`, `LEGITEXT…`, `JURITEXT…`…).
  Textes versionnés (LEGI) : état et dates de vigueur. Textes publiés (JORF) : date de publication (ADR 0009).
  Décisions (CASS, JADE, CONSTIT) : date de la décision (ADR 0005).

## Règles de travail
- Ne jamais lire `data/` (archives DILA + `legi.sqlite`, plusieurs Go) : utiliser `tests/fixtures/`.
  Pour explorer la base, passer par des requêtes SQL ciblées (`LIMIT`), jamais par une lecture du fichier.
- Décisions d'architecture : `docs/adr/`. Proposer une nouvelle décision plutôt que s'en écarter.
- Lancer les tests avant de déclarer une tâche terminée.
- Code et identifiants en anglais ; interface, documentation et messages de commit en français.

## Environnement
- Python tourne **uniquement dans le conteneur `dev`** (`compose.yaml`) : Python 3.14, legi.py et dépendances
  figés dans `requirements.txt`. Le dépôt est monté sur `/app`, sans réseau. Jamais de Python ni de venv sur l'hôte.
  - Construire l'image : `docker compose build dev` (après toute modification de `requirements.txt` ou du `Dockerfile`).
  - Lancer une commande : `docker compose run --rm dev python …`
- legi.py ne remplit une base vide qu'à partir d'une archive dont le nom contient `legi_global_`.
  Les fixtures (`tests/fixtures/README.md`) fournissent un échantillon global et un delta.
- Pas de `sqlite3` en ligne de commande : utiliser le module Python `sqlite3` (dans le conteneur).
- Ne jamais lancer de commande avec `sudo`.

## Commandes
- Tests : `docker compose run --rm dev python -m pytest`
- Linter : `docker compose run --rm dev ruff check .` (configuration dans `pyproject.toml`).
- Contrôle des derniers deltas DILA (ADR 0011, job nocturne) : `python -m legiclone.deltacheck download .deltas` (réseau :
  `docker run --rm -v "$PWD:/app" -w /app --user "$(id -u):$(id -g)" legiclone-dev …`) puis `docker compose run --rm dev python -m legiclone.deltacheck check .deltas`.
- CI (`.github/workflows/`) : `ci.yml` (PR : ruff, tests, airgap), `release.yml` (tag `vX.Y.Z` : GHCR + kit en release), `nightly.yml` (deltas).
- Import LEGI complet (legi.py + index `lc_*` + plein texte) : `docker compose run --rm dev python -m legiclone import legi`
  (écrit dans `data/legi.sqlite` et `data/legi-fts.sqlite`).
- Import CONSTIT (index et plein texte compris) : `docker compose run --rm dev python -m legiclone import constit`
  (archives `*constit_global_*` et `CONSTIT_*` de `data/tarballs`, écrit `data/constit.sqlite` et `data/constit-fts.sqlite`).
- Import CASS (index et plein texte compris) : `docker compose run --rm dev python -m legiclone import cass`
  (archives `*cass_global_*` et `CASS_*` de `data/tarballs`, écrit `data/cass.sqlite` et `data/cass-fts.sqlite`).
- Import JADE (index et plein texte compris) : `docker compose run --rm dev python -m legiclone import jade`
  (archives `*jade_global_*` et `JADE_*` de `data/tarballs`, écrit `data/jade.sqlite` et `data/jade-fts.sqlite`).
- Import JORF (index et plein texte compris) : `docker compose run --rm dev python -m legiclone import jorf`
  (archives `*jorf_global_*` et `JORF_*` de `data/tarballs`, écrit `data/jorf.sqlite` et `data/jorf-fts.sqlite`).
- Site web, API REST et serveur MCP (`/mcp`) : `docker compose run --rm dev python -m legiclone serve` (ouvre chaque fonds `data/<fonds>.sqlite` + `data/<fonds>-fts.sqlite` présent, ADR 0008).
- Régénérer la fixture LEGI : `docker compose run --rm dev python scripts/make_legi_fixture.py`
- Régénérer la fixture CONSTIT : `docker compose run --rm dev python scripts/make_constit_fixture.py` (`--stats` : décompte par nature).
- Procédure airgap (ADR 0007, `docs/INSTALL.md`) : `sync [--fonds legi,constit]` (seul accès réseau) produit un bundle signé de tous les fonds ;
  `import bundle <rép.> [--data-dir …]` le vérifie puis importe chacun de ses fonds.
  Image de production : cible `prod` du `Dockerfile`, service compose `app`. Test complet sans réseau, sur l'hôte : `scripts/airgap-test.sh`.
- Version : `pyproject.toml`, `legiclone/__init__.py` (`__version__`) et les défauts de `LEGICLONE_VERSION`
  (`Dockerfile`, `compose.yaml`), à modifier ensemble (vérifié par `tests/test_bundle.py`).
