# ADR 0005 — Import des fonds hors LEGI et modèle commun aux fonds

- **Statut** : accepté, modifié par [ADR 0009](0009-jorf-textes-publies.md) (JORF)
- **Date** : 2026-11-28

## Contexte
La v1 couvre JORF, CASS, JADE et CONSTIT en plus de LEGI (`docs/VISION.md`). legi.py ne traite que LEGI. Ces fonds diffèrent par leur structure :
- **JORF** : des textes tels que publiés, avec articles et sections, proches de LEGI mais sans consolidation ;
- **CASS, JADE, CONSTIT** : des décisions de justice, sans vigueur datée ni versions, avec juridiction, date, numéro, solution et texte.

Ces fonds arrivent après LEGI (`docs/ROADMAP.md`, étape 5).

## Décision
- Chaque fonds dispose d'un **importeur propre** (`legiclone.importers.<fonds>`) qui lit les archives `.tar.gz` sans les extraire sur disque (`libarchive-c`, déjà requis par legi.py) et parse le XML en flux (`lxml.iterparse`). Il gère l'archive globale puis les deltas, dans l'ordre.
- On crée **une base SQLite par fonds** (`jorf.sqlite`, `cass.sqlite`, `jade.sqlite`, `constit.sqlite`), avec un schéma propre à LegiClone. Chaque base contient une table `meta` (fonds, date du corpus, version du schéma).
- Le **noyau** expose un modèle commun **minimal**, `Document` : fonds, identifiant DILA, titre, nature, date de référence, date du corpus du fonds. Deux spécialisations le complètent :
  - **texte versionné** (LEGI, JORF) : état, dates de vigueur, sommaire, articles, liens ;
  - **décision** (CASS, JADE, CONSTIT) : juridiction, date, numéro, solution. Ni « à une date », ni historique.
- La **recherche** utilise un index FTS par fonds (ADR 0006). Une recherche sur plusieurs fonds renvoie des **résultats groupés par fonds**, car les scores BM25 de deux index différents ne se comparent pas.
- Le schéma de chaque fonds est documenté dans `docs/data-model.md` (une section par fonds), à partir des fixtures et de requêtes ciblées.

## Alternatives écartées
- **Une base unique pour tous les fonds** : un import ou une reconstruction d'un fonds bloquerait les autres, et le basculement atomique se ferait par fonds de toute façon.
- **Forcer la jurisprudence dans le modèle LEGI** (fausses dates de vigueur) : on afficherait un état et des dates qui n'existent pas, en contradiction avec l'exigence de fidélité.
- **Outils tiers existants pour ces fonds** : non retenus sans évaluation (maintenance, licence, couverture). À réexaminer si l'effort d'import se révèle trop lourd.

## Conséquences
- Quatre importeurs à écrire et à tester. Il faudra des fixtures par fonds dans `tests/fixtures/`.
- L'API et le MCP indiquent toujours le fonds et la date du corpus **de ce fonds**, car les fonds ne sont pas mis à jour en même temps.
- L'exigence « état et dates de vigueur » de `CLAUDE.md` ne s'applique qu'aux textes versionnés. Pour les décisions, on affiche la date de la décision. `CLAUDE.md` est à préciser en ce sens.
- Les préfixes d'identifiants (`JORFTEXT`, `JURITEXT`, `CETATEXT`, `CONSTEXT`…) sont à vérifier sur les archives réelles.
