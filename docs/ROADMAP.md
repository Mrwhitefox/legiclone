# Feuille de route

## Étape 0 — Mise en place du dépôt ✅
- Données rangées dans `data/` (ignoré par git), échantillon de test dans `tests/fixtures/`.
- `CLAUDE.md`, `.claude/settings.json`, `.gitignore`.

## Étape 1 — Cadrage (Opus, mode plan)
- Documenter le modèle de données de `legi.sqlite` dans `docs/data-model.md` (par requêtes SQL).
- Rédiger `docs/VISION.md` (interview) et fixer le périmètre de la première version :
  fonds LEGI seul, lecture d'un article à une date, recherche plein texte, API, MCP, Docker.
- Décisions d'architecture dans `docs/adr/` :
  1. Corpus hors git et format du bundle (archives DILA + sommes SHA-256 signées).
  2. Stockage : SQLite + index plein texte FTS5.
  3. Stack applicative (Python).
  4. Réutilisation de legi.py, isolé derrière un module interne.

## Étape 2 — Première version de bout en bout (Sonnet)
Import → noyau (requêtes « à une date ») → API REST → page web minimale sans CDN → tests sur fixtures.

## Étape 3 — Serveur MCP
Adaptateur fin au-dessus du noyau, servi en HTTP.

## Étape 4 — Docker et procédure airgap
Commandes `sync` (côté connecté) et `import` (côté airgappé), `docker save` / `docker load`,
test du `docker compose` sans réseau, documentation d'installation.

## Étape 5 — Intégration continue et publication
- Chaque PR : linter + tests.
- Chaque version : images Docker publiées + archive `docker save` jointe à la release.
- Chaque nuit : import du dernier delta DILA pour détecter un changement de format.
- Publication du dépôt public (choix de la licence du code : EUPL-1.2 envisagée).

## Plus tard
Autres fonds (JORF, KALI, jurisprudence), recherche sémantique avec un modèle local.
