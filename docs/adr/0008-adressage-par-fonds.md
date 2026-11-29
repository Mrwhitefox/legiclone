# ADR 0008 — Adressage par fonds : URL, enveloppe, découverte des bases

- **Statut** : accepté
- **Date** : 2026-11-29

## Contexte
L'ADR 0005 prévoit une base SQLite par fonds et des réponses qui citent la date du corpus **de chaque fonds**.
Jusqu'à l'étape 5.1, l'application ne servait que LEGI : les pages web (`/textes/{cid}`, `/articles/{id}`)
n'indiquaient pas de fonds, l'enveloppe de l'API et du MCP ne contenait que `source` et `corpus_date`, et
`serve` ouvrait un seul fichier. Or le JORF utilisera aussi des identifiants `JORFTEXT…`, déjà employés comme
`cid` des textes non codifiés dans LEGI : sans préfixe, les URL entreraient en collision.

## Décision
- **URL préfixées par le fonds**, en minuscules : `/api/<fonds>/…` pour l'API (déjà le cas pour LEGI) et
  `/<fonds>/…` pour le web (`/legi/textes/{cid}`, `/legi/articles/{id}`). Les anciennes URL web sans préfixe
  redirigent (301) vers LEGI. La recherche web `/recherche` et l'accueil restent communs à tous les fonds.
- **Enveloppe** : toute réponse d'un fonds porte `fonds`, `source`, `corpus_date` (API, MCP, erreurs comprises).
  Une réponse qui ne relève d'aucun fonds en particulier (`/api/corpus`, outil `corpus_info`, route inconnue) cite
  chaque fonds chargé avec sa source et sa date.
- **Routes communes** : `GET /api/corpus` (fonds chargés) et `GET /api/{fonds}/documents/{id}` (modèle commun
  `Document`), avec leur équivalent MCP (`corpus_info`, `get_document`). Les routes et outils propres à un type
  de fonds (texte versionné, décision) restent sous le préfixe du fonds.
- **Découverte des bases** : `serve` ouvre chaque fonds connu dont `<fonds>.sqlite` existe dans le répertoire de
  données, avec `<fonds>-fts.sqlite` s'il existe (`legiclone.store.Library`). Aucun fonds trouvé : refus de démarrer.

## Alternatives écartées
- **Garder les URL LEGI sans préfixe** et préfixer seulement les nouveaux fonds : schéma asymétrique, et collision
  `JORFTEXT…` entre LEGI et JORF.
- **Router par préfixe d'identifiant** (`LEGIARTI` → LEGI, `JURITEXT` → CASS…) : ambigu pour `JORFTEXT…`.
- **Liste des fonds fixée par configuration** : un fichier de plus à maintenir en airgap ; la présence de la base
  suffit.

## Conséquences
- Chaque nouveau fonds ajoute sa clé à `legiclone.store.FONDS`, son routeur API, ses outils MCP et ses pages web.
- Le *healthcheck* Docker interroge `/api/corpus`.
- Les liens web externes vers les anciennes URL restent valides grâce aux redirections.
