---
name: nouveau-fonds
description: Procédure pour ajouter un fonds DILA (JORF, CASS, JADE, CONSTIT…) à LegiClone, de la fixture jusqu'au web, à l'API et au MCP. À utiliser quand on démarre l'import d'un nouveau fonds (étape 5 de docs/ROADMAP.md).
argument-hint: <FONDS>
---

# Ajouter le fonds $ARGUMENTS

Références : ADR 0005 (modèle commun, une base par fonds), ADR 0006 (index après import),
`docs/data-model.md`, `tests/fixtures/README.md`. Respecter `CLAUDE.md` (pas de lecture de `data/`).

Travailler **étape par étape**, en mode plan, et s'arrêter pour validation à la fin de chaque étape.
Si l'étape « Socle commun » (5.1) n'est pas terminée, le signaler et s'arrêter.

## 1. Fixture
- Vérifier que l'utilisateur a déposé une archive globale et au moins un delta du fonds dans `data/tarballs/`
  (sinon, lui demander de les télécharger depuis l'open data DILA : le conteneur n'a pas de réseau).
- Écrire `scripts/make_<fonds>_fixture.py` sur le modèle de `scripts/make_legi_fixture.py` :
  un petit échantillon représentatif, fichiers XML non modifiés, chemins et dates d'origine conservés.
- Documenter l'échantillon dans `tests/fixtures/README.md` (source, licence, contenu, cas particuliers).

## 2. Exploration
- Déléguer la lecture des XML de la fixture au sous-agent `xml-explorer`. Ne pas lire les XML soi-même.
- Relever : identifiants (préfixes réels), champs de date, champs HTML, liens vers d'autres fonds,
  format des suppressions dans les deltas.

## 3. Modèle de données
- Ajouter une section au fonds dans `docs/data-model.md` : schéma SQLite proposé, correspondance avec le XML,
  conventions et pièges.
- Si un choix contredit un ADR, proposer un nouvel ADR plutôt que s'en écarter.

## 4. Importeur
- `legiclone.importers.<fonds>` : lecture des `.tar.gz` sans extraction (`libarchive-c`), XML en flux
  (`lxml.iterparse`), archive globale puis deltas dans l'ordre, suppressions, table `meta`.
- Tests : import de la fixture, delta, suppression, idempotence.

## 5. Index
- Index et index plein texte du fonds selon l'ADR 0006, testés sur la fixture.

## 6. Branchement
- Noyau, API, MCP, web. Chaque résultat porte le fonds, l'identifiant DILA, la source et la date du corpus du fonds ;
  pour une décision, la date de la décision (pas d'état ni de vigueur).
- Mettre à jour le README (routes) et `CLAUDE.md` (commande d'import du fonds).

## Fin
- Lancer `docker compose run --rm dev python -m pytest`.
- Demander à l'utilisateur de lancer l'import complet sur les vraies archives.
- Proposer d'enrichir ce skill avec ce qui a été appris sur ce fonds (section ci-dessous).

## Leçons des fonds précédents
(à compléter après chaque fonds)
