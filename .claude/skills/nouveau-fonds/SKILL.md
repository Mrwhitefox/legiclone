---
name: nouveau-fonds
description: Procédure pour ajouter un fonds DILA (JORF, CASS, JADE, CONSTIT…) à LegiClone, de la fixture jusqu'au web, à l'API et au MCP. À utiliser quand on démarre ou reprend l'import d'un nouveau fonds (étape 5 de docs/ROADMAP.md).
argument-hint: <FONDS>
---

# Ajouter le fonds $ARGUMENTS

Références : ADR 0005 (modèle commun, une base par fonds), ADR 0006 (index après import),
`docs/data-model.md`, `tests/fixtures/README.md`. Respecter `CLAUDE.md` (pas de lecture de `data/`).
Si l'étape « Socle commun » (5.1) n'est pas terminée, le signaler et s'arrêter.

## Une session par étape

Le travail se fait **une étape par session**, pour que le contexte reste petit.
Le fichier d'état `docs/fonds/<fonds>.md` (nom du fonds en minuscules) relie les sessions.

**Au démarrage** :
- Si le fichier d'état existe, le lire **en premier**. Il remplace l'historique : ne pas relire ce qu'il résume
  ni refaire les étapes cochées. Reprendre à la première étape non cochée.
- Sinon, le créer à partir du modèle ci-dessous et commencer à l'étape 1.
- Lire dans `.claude/skills/nouveau-fonds/lecons.md` la partie utile à l'étape en cours, pas tout le fichier.

**Pendant l'étape** : passer en mode plan, puis réaliser l'étape. Ne lire que les fichiers modèles indiqués pour l'étape.

**À la fin de l'étape** :
1. Lancer les tests du fonds (voir « Tests »).
2. Mettre à jour le fichier d'état : cocher l'étape, noter les décisions prises et les fichiers créés. Rester bref.
3. S'arrêter pour validation, et dire à l'utilisateur : « Étape N terminée. Après validation : `/clear` puis `/nouveau-fonds <FONDS>` ».

Modèle du fichier d'état :

```markdown
# Fonds <FONDS> : état de l'import

Type : décisions | textes versionnés. Fonds modèle : CONSTIT | LEGI.

## Étapes
- [ ] 1. Fixture
- [ ] 2. Exploration
- [ ] 3. Modèle de données
- [ ] 4. Importeur
- [ ] 5. Index
- [ ] 6. Branchement
- [ ] 7. Procédure airgap

## Décisions et faits établis
<!-- identifiants, dates, pièges du XML, choix de schéma… une ligne chacun -->

## Fichiers créés ou modifiés
```

## Tests

- Pendant le travail : `docker compose run --rm dev python -m pytest -q --tb=short -k <fonds>`.
- Pour les étapes 6, 7 et la fin : la suite complète, `docker compose run --rm dev python -m pytest -q --tb=short`.

## Fichiers modèles

Pour un fonds de **décisions** (CASS, JADE), copier l'existant de CONSTIT au lieu de chercher dans le code.
Pour des **textes versionnés** (JORF), partir de LEGI (`importers/legi.py`, `store/legi.py`).

| Étape | Fichiers modèles (CONSTIT) |
|---|---|
| 1. Fixture | `scripts/make_constit_fixture.py`, section CONSTIT de `tests/fixtures/README.md` |
| 3. Modèle | section CONSTIT de `docs/data-model.md` |
| 4–5. Importeur, index | `legiclone/importers/constit.py`, `tests/test_import_constit.py` |
| 6. Branchement | `legiclone/store/constit.py` (le store suffit si `kind = "decisions"`), `tests/test_constit.py` |
| 7. Airgap | `download_constit` et `FONDS_SPECS` (`legiclone/bundle.py`), `_sync` (`legiclone/__main__.py`), `tests/test_bundle.py`, `scripts/airgap-test.sh` |

## 1. Fixture
- Vérifier que l'utilisateur a déposé une archive globale et au moins un delta du fonds dans `data/tarballs/`
  (sinon, lui demander de les télécharger depuis l'open data DILA : le conteneur n'a pas de réseau).
- Écrire `scripts/make_<fonds>_fixture.py` sur le modèle indiqué, avec le mode `--stats` :
  un petit échantillon représentatif, fichiers XML non modifiés, chemins et dates d'origine conservés.
- Documenter l'échantillon dans `tests/fixtures/README.md` (source, licence, contenu, cas particuliers).

## 2. Exploration
- Déléguer la lecture des XML de la fixture au sous-agent `xml-explorer`. Ne pas lire les XML soi-même.
- Relever : identifiants (préfixes réels), champs de date, champs HTML, liens vers d'autres fonds,
  format des suppressions dans les deltas. Reporter l'essentiel dans le fichier d'état.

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
- Lancer la suite complète des tests.
- Demander à l'utilisateur de lancer l'import complet sur les vraies archives.
- Proposer d'ajouter à `lecons.md` une section sur ce fonds : ce que le fichier d'état contient de réutilisable.
