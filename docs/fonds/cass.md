# Fonds CASS : état de l'import

Type : décisions. Fonds modèle : CONSTIT.

## Étapes
- [x] 1. Fixture
- [x] 2. Exploration
- [x] 3. Modèle de données
- [x] 4. Importeur
- [x] 5. Index
- [x] 6. Branchement
- [x] 7. Procédure airgap

## Décisions et faits établis
- Archives : `Freemium_cass_global_20261108-140000.tar.gz` (145 421 XML), deltas `CASS_20261123-213608`, `CASS_20261124-221545`, `CASS_20261125-221117`.
- Identifiant `JURITEXT…` (seul préfixe). `NUMERO_AFFAIRE` (pourvoi) : absent (26 507), multiple (3 714), et partagé par plusieurs décisions (18-18542, 21-86418).
- Contient le Tribunal des conflits (`JURIDICTION`, 700 décisions, `FORMATION` vide). Toutes `PUBLI_BULL publie="oui"`.
- Chemins : global `cass/global/<civile|sociale|criminelle|commerciale|JURI>/…/JURI/TEXT/…` ; delta préfixé `<date>/juri/` ; pas de liste de suppression dans le delta du 2026-11-25.
- `SOLUTION` en texte libre non normalisé ; `NATURE` vide (377) ; dates dès 1800 ; `CONTENU` vide (2 929) ou jusqu'à 1,1 Mo, `br` surtout, `p`/`font` rares.
- `LIEN` : 183 788 `CITATION` sans `id` ni `cidtexte` (citations textuelles, aucun lien LEGI exploitable) ; 614 `SUITE_PROCEDURALE` avec `id=JURITEXT…`.
- Balises présentes partout : voir sortie `--stats` (META_JURI_JUDI : NUMEROS_AFFAIRES, PUBLI_BULL, FORMATION, FORM_DEC_ATT, DATE_DEC_ATT, SIEGE_APPEL, PRESIDENT, AVOCAT_GL, AVOCATS, RAPPORTEUR, ECLI ; TEXTE : SOMMAIRE/SCT/ANA, CITATION_JP, CONTENU).
- XML : racine `TEXTE_JURI_JUDI`, UTF-8, sans namespace. Blocs : `META_COMMUN` (ID, ANCIEN_ID, ORIGINE=JURI, URL, NATURE), `META_JURI` (TITRE, DATE_DEC, JURIDICTION, NUMERO, SOLUTION), `META_JURI_JUDI`, `TEXTE` (BLOC_TEXTUEL/CONTENU, SOMMAIRE/SCT@ID@TYPE + ANA@ID, CITATION_JP/CONTENU), `LIENS/LIEN`.
- Différences avec CONSTIT : pas de LOI_DEF, SAISINES, OBSERVATIONS, NOR ; ECLI dans META_JURI_JUDI, souvent absent. Le contrôle CONSTIT (ID, NATURE, NUMERO, DATE_DEC obligatoires) rejetterait des décisions : seuls ID et DATE_DEC sont toujours présents.
- `ANCIEN_ID` : vide ou ancien format `CX…X000`, inutilisable. `NUMERO` (registre, ex. P2000653, T1704078 pour le TC) : souvent vide.
- `NUMERO_AFFAIRE` : `NN-NNNNN` sans point (exception `6C-RD036`), jusqu’à 59 par décision ; le TITRE les écrit pointés (`07-21.881`).
- `ECLI` : `ECLI:FR:CCASS:AAAA:<code>` ou `ECLI:FR:TC:AAAA:<num>`.
- Dates : `DATE_DEC` `AAAA-MM-JJ` toujours présente, dès 1858, pas de bouche-trou vu ; `DATE_DEC_ATT` ISO ou vide ; `FORM_DEC_ATT` libre (contient parfois une date non ISO).
- `FORMATION` : codes (CHAMBRE_CRIMINELLE, CHAMBRE_CIVILE_1/2/3, ASSEMBLEE_PLENIERE, CHAMBRE_MIXTE, CHAMBRES_REUNIES, ORDONNANCE_PREMIER_PRESIDENT, COMMISSION_REPARATION_DETENTION…), vide possible. `NATURE` : ARRET, AUTRES_DECISIONS, ORDONNANCE, AVIS, vide. `SOLUTION` : casse et ponctuation variables, garder la valeur brute.
- `PUBLI_BULL@publie` toujours `oui` ; texte vide ou « Bulletin 2009, I, n° 83 ». SIEGE_APPEL, JURI_PREM, LIEU_PREM, DEMANDEUR, DEFENDEUR toujours vides ; PRESIDENT, AVOCAT_GL, AVOCATS, RAPPORTEUR parfois remplis (espaces à retirer).
- HTML : CONTENU et CITATION_JP en `br` / `br clear="none"`, `p` rare ; entités numériques cp1252 (`&#133;`, `&#147;`, `&#148;`, `&#156;`) qui donnent U+0080–U+009F : les remapper via cp1252. Tabulations et NBSP possibles. SCT/ANA en texte brut.
- Liens : `CITATION` sans id (texte libre, ne pas résoudre) ; `SUITE_PROCEDURALE` avec `id=JURITEXT…`, `datesignatexte`. Aucun lien LEGI/JORF.
- Delta : mêmes balises, aucun `liste_suppression_*.dat` observé (format supposé identique à LEGI, test synthétique). Chambre absente possible dans le chemin global (`cass/global/JURI/…`).

- Schéma (`docs/data-model.md`, section CASS K1–K5) : `decisions` + tables annexes `affaires` (pourvois), `sommaires` (SCT/ANA ordonnés), `liens` (CITATION, SUITE_PROCEDURALE) ; `ANCIEN_ID` et champs toujours vides non stockés.
- Pourvoi stocké sans point, recherche normalisée (`07-21.881` → `07-21881`). Entités cp1252 remappées à l’import (fonction à ajouter dans `legiclone.text`).
- FTS `cass-fts.sqlite` : colonnes `titre`, `sommaire`, `texte`. Étape 6 : `Decision.nature`/`number` à rendre optionnels, ajouter formation, pourvois, sommaire, Bulletin, suites.
- Étape 4 : `import_cass(db_path, tarballs_dir)`, sans index ni FTS (étape 5 : ajouter `fts_path`, `create_indexes`, `build_fts` comme CONSTIT).
  Seuls ID et DATE_DEC obligatoires. Une décision réécrite ou supprimée l'est aussi dans `affaires`, `sommaires` et `liens`.
  `fix_cp1252` appliqué à tous les champs texte et au HTML. Fixtures : 21 + 23 = 44 décisions, sans recouvrement.
- Une `CITATION` peut avoir un texte vide (texte NULL). La cible SUITE_PROCEDURALE peut être hors CASS (cour d'appel, ex. JURITEXT000018641658).
- Textes de SCT gardés bruts (doubles espaces `-  `), comme PRESIDENT (« Président : M. Lemontey . »).
- Étape 5 : `import_cass(db_path, tarballs_dir, fts_path)` ; `CASS_INDEXES` (7 index `lc_*`, K3), `create_indexes`, `build_fts` comme CONSTIT.
  FTS : `sommaire` = SCT + ANA dans l'ordre (`group_concat` sur sous-requête triée), `texte` = contenu + citation_jp sans ligne vide. `cass_import` renvoie `(db, fts, corpus)`.
- `&lt;br/&gt;` doublement échappé dans `CITATION_JP` (JURITEXT000007046800) : rétabli en `<br/>` à l'import (`_html`), noté en K5.

- Étape 6 : `Decision` généralisé (nature/number optionnels, champs par fonds avec défaut, `RelatedDecision`) ; base `DecisionStore` (`store/decisions.py`) partagée avec CONSTIT ; `CassStore` (`titled`, `number_hint`).
  Recherche par numéro : ECLI, sinon pourvoi normalisé (`normalize_case_number`), sinon registre. `DecisionHit.number` = pourvois. Aucun lien inverse SUITE_PROCEDURALE dans la fixture (cibles = cours d'appel).
  `test_legi_schema_confined` autorise `store/cass.py` et `importers/cass.py` (tables homonymes `sommaires`, `liens`).

- Étape 7 : `download_cass` (`/CASS`), entrée `cass` de `FONDS_SPECS` (globale `(?:.+_)?cass_global_`, delta `CASS_`). Bundle des fixtures : `legiclone-bundle-20261125` (delta CASS le plus récent).
  `test_verify_refuses` : numéro de ligne de SHA256SUMS dérivé de `BUNDLE_FILES` (plus à retoucher à chaque fonds).

## Fichiers créés ou modifiés
- `scripts/make_cass_fixture.py` (mode `--stats`, réduction des deltas > 2 Mo)
- `tests/fixtures/cass_sample.txt`, `tests/fixtures/cass_global_20261108-140000.tar.gz`, `tests/fixtures/CASS_20261125-221117.tar.gz`
- `tests/fixtures/README.md` (section CASS)
- `docs/data-model.md` (section CASS)
- `legiclone/text.py` (`fix_cp1252`), `tests/test_text.py`
- `legiclone/importers/cass.py`, `tests/test_import_cass.py`, `tests/conftest.py` (`cass_import`, `cass_db`) ; étape 5 : mêmes fichiers + K5 de `docs/data-model.md`
- Étape 6 : `legiclone/models.py`, `legiclone/store/decisions.py`, `legiclone/store/cass.py`, `legiclone/store/constit.py`, `legiclone/store/__init__.py`,
  `legiclone/__main__.py` (`import cass`), `legiclone/api.py`, `legiclone/mcp.py`, `legiclone/web/__init__.py`, gabarits `decision.html`, `decisions.html`, `home.html`, `_macros.html`,
  `tests/test_cass.py`, `tests/conftest.py` (`make_full_app(cass=True)`), `tests/test_store_legi.py`, README, `CLAUDE.md`, K3 de `docs/data-model.md`
- Étape 7 : `legiclone/importers/cass.py` (`download_cass`), `legiclone/bundle.py`, `legiclone/__main__.py` (`_sync`), `tests/test_bundle.py`,
  `scripts/airgap-test.sh`, `docs/INSTALL.md`, ADR 0007
