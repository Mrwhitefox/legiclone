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

## 7. Procédure airgap
- `download_<fonds>` dans l'importeur : appelle `legiclone.importers.legi.download_dila(tarballs, "/<FONDS>")`
  (seul module autorisé à lancer legi.py, ADR 0004).
- Entrée dans `FONDS_SPECS` (`legiclone/bundle.py`) : regex des archives globale et delta, import, exception ;
  le téléchargement dans `_sync` (`legiclone/__main__.py`).
- Tests de `tests/test_bundle.py` (fixture `tarballs`, `ARCHIVES`) et contrôle du fonds dans `scripts/airgap-test.sh`.

## Fin
- Lancer `docker compose run --rm dev python -m pytest`.
- Demander à l'utilisateur de lancer l'import complet sur les vraies archives.
- Proposer d'enrichir ce skill avec ce qui a été appris sur ce fonds (section ci-dessous).

## Leçons des fonds précédents

### CONSTIT (5.2, 2026-11-29)
- **Accès à `data/`** : l'agent ne peut ni lire ni explorer `data/`, même via le conteneur (refusé par le classifieur).
  Seul `ls data/tarballs` est autorisé. C'est donc l'utilisateur qui lance le script de fixture et colle la sortie.
- **Choisir l'échantillon sans voir les données** : le script de fixture a un mode `--stats` (décompte par nature,
  avec exemples d'identifiants), que l'utilisateur lance d'abord. L'échantillon se désigne par numéro + nature
  ou par identifiant DILA, et doit couvrir les cas tordus que `--stats` révèle.
- **Archives** : nom de l'archive globale `Freemium_<fonds>_global_AAAAMMJJ-HHMMSS.tar.gz`, deltas `<FONDS>_AAAAMMJJ-HHMMSS.tar.gz`.
  Le delta reprend l'arborescence du global sous un dossier daté, sans dossier `delta/`. Un delta fait quelques dizaines de Ko :
  on le copie en entier dans les fixtures. Le format des suppressions (`liste_suppression_*.dat`) n'a pas été observé
  sur CONSTIT. Il est supposé identique à LEGI et testé avec un delta synthétique fabriqué dans le test.
- **Identifiant** : seul l'identifiant DILA est unique. Le numéro d'une décision ne l'est pas, même avec la nature
  (`61-1` AUTR/AR16, `2022-5813 AN /` publié deux fois). Les numéros composés (`et autres`, `R`, `1230/1231`) se stockent tels quels.
- **XML** : champs vides fréquents (→ `NULL`), valeurs bouche-trous (`2999-01-01`, `SUPPRIME`), titres avec espaces finaux.
  Le corps ne contient que des `<br/>` : `legiclone.text.html_to_text` suffit. Pas de lien vers LEGI ou JORF.
- **Importeur** : schéma propre au fonds, table `archives` pour l'idempotence, reconstruction dans un `.tmp` puis `rename`.
  Le plein texte n'est reconstruit que s'il est périmé, pour que la base reste identique à l'octet près si rien ne change.
- **Branchement des décisions, réutilisable pour CASS et JADE** :
  - modèles `Decision` et `DecisionHit` ;
  - attribut `kind = "decisions"` sur le store ;
  - `decisions_router` dans l'API ;
  - outils MCP `get_decision`, `find_decisions` et `search_decisions`, avec un paramètre `fonds` ;
  - pages `/<fonds>/decisions…`, et le fonds proposé dans la recherche commune.

  Un nouveau fonds de décisions n'a qu'à fournir un store qui suit `ConstitStore`.
- **Pièges de test** : les pages web ne doivent contenir aucune URL externe (le test `REMOTE`), donc `URL_CC` est absente du web.
  Vérifier les hypothèses sur le contenu (« aucune QPC ne parle d'association ») avant de les écrire dans un test.
- **Procédure airgap** (faite après coup, maintenant étape 7) : le nom du bundle suit le delta le plus récent de tous
  les fonds ; une archive CONSTIT est petite, mais le bundle reste complet (une globale par fonds).
