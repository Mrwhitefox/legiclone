# Feuille de route

## Étape 0 — Mise en place du dépôt ✅
- Données rangées dans `data/` (ignoré par git), échantillon de test dans `tests/fixtures/`.
- `CLAUDE.md`, `.claude/settings.json`, `.gitignore`.

## Étape 1 — Cadrage (Opus, mode plan) ✅
- Documenter le modèle de données de `legi.sqlite` dans `docs/data-model.md` (par requêtes SQL).
- Rédiger `docs/VISION.md` (interview) et fixer le périmètre de la première version :
  fonds LEGI, JORF, CASS, JADE et CONSTIT ; lecture d'un article à une date, historique, sommaire daté,
  liens entre textes, recherche plein texte ; web, API, MCP, Docker.
- Décisions d'architecture dans `docs/adr/` :
  1. Corpus hors git et format du bundle (archives DILA + sommes SHA-256 signées).
  2. Stockage : SQLite + index plein texte FTS5.
  3. Stack applicative (Python).
  4. Réutilisation de legi.py, isolé derrière un module interne.
  5. Import des fonds hors LEGI (JORF, CASS, JADE, CONSTIT) et modèle commun aux fonds.
  6. Index et index plein texte FTS5 construits après chaque import.

## Étape 2 — Première version de bout en bout sur LEGI (Sonnet)
LEGI seul, pour valider la chaîne complète avant d'ajouter les autres fonds.
Import → noyau (requêtes « à une date ») → API REST → page web minimale sans CDN → tests sur fixtures.

## Étape 3 — Serveur MCP ✅
Adaptateur fin au-dessus du noyau, servi en HTTP.

## Étape 4 — Docker et procédure airgap ✅
Commandes `sync` (côté connecté) et `import` (côté airgappé), `docker save` / `docker load`,
test du `docker compose` sans réseau, documentation d'installation.
Fait : `docs/INSTALL.md`, ADR 0007, `scripts/airgap-test.sh` (procédure complète sans réseau), `scripts/airgap-export.sh`.

## Étape 5 — Fonds JORF, CASS, JADE et CONSTIT
Un import par fonds (selon l'ADR 5), documentation du modèle de données de chaque fonds,
puis extension du noyau, de l'API, du MCP et du web. Pour la jurisprudence : recherche et lecture par identifiant.

## Étape 6 — Intégration continue et publication
- Chaque PR : linter + tests.
- Chaque version : images Docker publiées + archive `docker save` jointe à la release.
- Chaque nuit : import du dernier delta DILA pour détecter un changement de format.
- Publication du dépôt public (choix de la licence du code : EUPL-1.2 envisagée).

## Plus tard
Autres fonds (KALI…), recherche sémantique avec un modèle local.
