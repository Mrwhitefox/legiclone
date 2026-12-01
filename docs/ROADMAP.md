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
Selon l'ADR 0005. Une sous-étape = une ou deux sessions, en mode plan.
Pour la jurisprudence : recherche et lecture par identifiant (ni « à une date », ni historique).

### 5.1 Socle commun (Sonnet) ✅
Modèle commun `Document` (ADR 0005) ; noyau, API, MCP et web multi-fonds, LEGI restant le seul fonds branché.
*Terminé quand* tous les tests LEGI passent et que chaque réponse indique le fonds et la date du corpus de ce fonds.
Fait : `Document` et `Library` (`legiclone.store`), enveloppe `fonds/source/corpus_date`, `/api/corpus`, `/api/{fonds}/documents/{id}`, outil MCP `get_document`, URL web préfixées par fonds (ADR 0008).

### 5.2 CONSTIT — premier fonds de décisions ✅
Petit fonds à la structure simple : valide le modèle « décision » à moindre coût.
Fait (2026-11-29) : fixture, importeur `legiclone.importers.constit`, index et plein texte, `ConstitStore`, routes `/api/constit/…`,
outils MCP `get_decision`, `find_decisions`, `search_decisions` (communs aux fonds de décisions), pages `/constit/decisions…`.
Import complet réussi sur les vraies archives (corpus du 2026-11-23). `sync` et `import bundle` traitent LEGI et CONSTIT.

### 5.3 CASS ✅
Décisions de justice : réutilisent l'essentiel de l'importeur et du modèle de 5.2.
Fait (2026-11-29) : fixture, importeur `legiclone.importers.cass` (pourvois, sommaires, liens, entités cp1252), index et plein texte,
base commune `DecisionStore` partagée avec CONSTIT, `CassStore` (recherche par ECLI, pourvoi ou numéro de registre), API, MCP et web.
Import complet réussi sur les vraies archives (corpus du 2026-11-25, 145 574 décisions). `sync` et `import bundle` traitent LEGI, CONSTIT et CASS.

### 5.4 JADE
Réutilise `DecisionStore` et les leçons de CASS (`.claude/skills/nouveau-fonds/lecons.md`).

### 5.5 JORF — en dernier
Proche de LEGI (articles, sections) mais sans consolidation, et le plus volumineux.

### Procédure pour chaque fonds (skill `/nouveau-fonds <FONDS>`)
1. Fixture : extrait d'une archive globale + un delta, script de régénération, `tests/fixtures/README.md`.
2. Exploration de la structure XML avec le sous-agent `xml-explorer` (Haiku).
3. Section du fonds dans `docs/data-model.md`, préfixes d'identifiants vérifiés.
4. Importeur `legiclone.importers.<fonds>` et ses tests : archive globale, deltas, suppressions.
5. Index plein texte du fonds (ADR 0006).
6. Branchement dans le noyau, l'API, le MCP et le web ; mise à jour du README.

*Terminé quand* les tests passent, l'import complet du fonds réussit sur les vraies archives,
et le fonds est consultable et cherchable par le web, l'API et le MCP.

### 5.6 Refonte de l’interface web ✅
Fait (2026-11-29, ADR 0010) : recherche unique tous fonds (vue « Tout », onglets avec compteurs, défilement infini),
ouverture directe par identifiant (LEGIARTI…, NOR, ECLI, pourvoi…), accueil en tuiles, codes épinglés et historique locaux,
page `/legi/codes`, aide MCP `/aide/mcp`, style inspiré du DSFR, JavaScript local en amélioration progressive.

### 5.7 Filtres et tri de la recherche ✅
Fait (2026-12-01, ADR 0012) : vigueur (`in_force`, `repealed`, `all`), nature, période, tri par date, juridiction et formation,
dans les stores, le web (`/recherche`, « Rechercher dans ce texte »), l'API REST et le MCP. Index FTS LEGI en version 2 : réimporter le plein texte LEGI.

## Étape 6 — Intégration continue et publication ✅
- Chaque PR : linter + tests.
- Chaque version : images Docker publiées + archive `docker save` jointe à la release.
- Chaque nuit : import du dernier delta DILA pour détecter un changement de format.
- Publication du dépôt public.

Fait (2026-11-29, ADR 0011) : ruff (`pyproject.toml`), workflows `ci.yml` (ruff, pytest, `scripts/airgap-test.sh`),
`release.yml` (tag `vX.Y.Z` : image GHCR + kit `scripts/airgap-export.sh` joint à la release),
`nightly.yml` (`python -m legiclone.deltacheck` : dernier delta de chaque fonds importé sans réseau sur les fixtures,
chemins XML inconnus signalés). `LICENSE` (EUPL-1.2), README (Contribuer, Licences), historique git vérifié.
Reste à faire à la main : passer le dépôt et le paquet GHCR en public, protéger `main`, créer le premier tag.

## Plus tard
Autres fonds (KALI…), recherche sémantique avec un modèle local.
