# Fonds JORF : état de l'import

Type : textes publiés (ADR 0009 : ni état ni vigueur). Fonds modèle : LEGI.

## Étapes
- [x] 1. Fixture
- [x] 2. Exploration
- [x] 3. Modèle de données
- [x] 4. Importeur
- [x] 5. Index
- [x] 6. Branchement
- [x] 7. Procédure airgap

## Décisions et faits établis
<!-- identifiants, dates, pièges du XML, choix de schéma… une ligne chacun -->
- Archives : `Freemium_jorf_global_20261108-140000.tar.gz` (1,75 Go), 40 deltas `JORF_*` du 2026-11-08 au 2026-11-29 (7 Ko à 8 Mo).
- Arborescence **à plat**, contrairement à LEGI : `jorf/global/{article/JORF/ARTI, section_ta/JORF/SCTA, texte/struct/JORF/TEXT,
  texte/version/JORF/TEXT, conteneur/JORF/CONT}`. Le texte parent se lit dans `CONTEXTE/TEXTE/@cid`, pas dans le chemin.
- Racines : `ARTICLE`, `SECTION_TA`, `TEXTELR`, `TEXTE_VERSION`, `JO` (conteneur `JORFCONT`, jusqu'à 100+ `LIEN_TXT`).
- Global : 7,2 M de XML (1,28 M textes, 2,87 M articles, 197 k sections, 32 k JO), 179 natures (ARRETE 57 %).
- **Pas de versions** : `ETAT` toujours vide, `DATE_DEBUT`/`DATE_FIN` des articles toujours `2999-01-01` (tout le global).
  L'état et la vigueur relèvent de LEGI → sujet central de l'étape 3, probablement un ADR (écart au modèle « textes versionnés »).
- Dates bouche-trou : `DATE_TEXTE` = `2999-01-01` (196 k textes), `DATE_PUBLI` = `2999-01-01` (685 textes, 3 JO).
- 304 k textes sans article ; NOR absent pour 241 k textes, NUM absent pour 1,1 M ; 1,4 M articles sans NUM. Jusqu'à 6 491 articles par texte.
- Dossier `eli/<nature>/<date>/<NOR>/jo/{texte,article_…}/versions.xml` (1,5 M, racine `VERSIONS` ou `ID`) : correspondance ELI ;
  une cinquantaine font 0 octet. Absent du delta de la fixture.
- Liens (`LIEN` des textes) vers JORF, LEGI, KALI, CNIL ; 52 `typelien`. HTML : `br`, `p`, `table`, `div`, `sup`, `font`…
  Entités cp1252 et `&lt;br` échappé (rares). Balises parasites `annotationia_…` (quelques fichiers).
- Aucune liste de suppression dans les 40 deltas : tester la suppression avec une archive fabriquée.
- Fixture : 15 textes + 2 JO + 5 ELI (dont 1 vide), 126 fichiers ; delta `JORF_20261129-002258` copié entier (recouvrement avec l'échantillon global non vérifié : à tester par archive fabriquée).

### Exploration (étape 2)
- Préfixes : `JORFTEXT` (CID = ID), `JORFARTI`, `JORFSCTA`, `JORFCONT` (racine `JO`). Article → texte par `CONTEXTE/TEXTE/@cid`.
- **Lien JORF → LEGI** : `VERSIONS/VERSION/LIEN_ART|LIEN_TXT` liste la version JORF (`etat=""`) et souvent la version LEGI
  (`LEGIARTI`/`LEGITEXT`, `etat` VIGUEUR, ABROGE, MODIFIE, PERIME) ; `CONTEXTE/TEXTE/TITRE_TXT` en double (JORF puis LEGI). Piste pour l'état : renvoyer vers LEGI.
- ARTICLE : `META_ARTICLE/NUM` (souvent vide), `TYPE` (AUTONOME | ENTIEREMENT_MODIF), `ID_ELI` partiel, `BLOC_TEXTUEL/CONTENU` HTML,
  `LIENS` toujours vide, `CONTEXTE/TEXTE/TM` sur un seul niveau.
- SECTION_TA : `ID` directement sous la racine (pas de META), `TITRE_TA`, `STRUCTURE_TA/LIEN_ART`, `COMMENTAIRE`.
- TEXTELR : `META_TEXTE_CHRONICLE` (`NOR`, `NUM`, `NUM_PARUTION`, `NUM_SEQUENCE`, `DATE_PUBLI`, `DATE_TEXTE`, `ORIGINE_PUBLI`, pages vides) ;
  `STRUCT` **plat** (`LIEN_ART` ordonnés par `@num` + `LIEN_SECTION_TA@niv`) : un article d'une section n'est que dans `STRUCTURE_TA` de la section.
  Ni `DERNIERE_MODIFICATION` ni `VERSIONS_A_VENIR`.
- TEXTE_VERSION : `TITRE`, `TITREFULL`, `AUTORITE`, `MINISTERE`, `MCS_TXT` ; `DATE_DEBUT`/`DATE_FIN` **vides** ; HTML : `NOTICE` (pas de `NOTA`),
  `VISAS`, `SIGNATAIRES`, `TP`, `ABRO`, `RECT`, `SM` ; `ENTREPRISE`, `DOMAINES` vides.
- JO : `META_CONTENEUR/{TITRE, NUM, DATE_PUBLI}`, sommaire `STRUCTURE_TXT/TM[@niv 1..4]/TITRE_TM` imbriqués, feuilles `LIEN_TXT[@idtxt, @titretxt]`.
  Conteneur « JOCE » (`JORFCONT000000001679`) : date 2999-01-01, sans NUM ni ELI.
- `LIEN` (TEXTE_VERSION seulement) : `cidtexte, id, typelien, sens, nortexte, num, numtexte, datesignatexte, naturetexte` ;
  cibles surtout LEGI (codes : `CODIFICATION`), rares KALI → à afficher, lien interne seulement si la cible est dans un fonds présent.
- HTML : `br, p, div, table/tr/td/th` (attributs `align, border, colspan, valign`) ; entité `&#156;` (cp1252) → `fix_cp1252`.
- ELI `versions.xml` : `<VERSIONS><VERSION id=JORFTEXT…/>` ou `<ID>JORFCONT…</ID>`, ou vide ; chemins non paddés. Redondant avec `ID_ELI` : à ignorer probablement.
- Delta : chemins préfixés `<horodatage>/jorf/global/…` ; aucun identifiant commun avec le global de la fixture (mise à jour à tester par archive fabriquée).

### Modèle (étape 3)
- ADR 0009 : JORF = « texte publié », 3e spécialisation de `Document` ; date de référence `DATE_PUBLI` ; état/vigueur lus dans LEGI via `versions_legi` si `legi.sqlite` présent. ADR 0005 et `CLAUDE.md` amendés.
- Tables (`docs/data-model.md`, section JORF) : `textes` (TEXTELR + TEXTE_VERSION fusionnés), `articles`, `sections`, `sommaires` (`_source`), `conteneurs`, `conteneurs_sommaires`, `versions_legi`, `liens` (tels quels), `archives`, `meta`.
- 2999-01-01 et chaînes vides → NULL ; HTML brut ; `eli/` ignoré ; delta : supprimer les lignes dépendantes avant remplacement.
- FTS : `articles_fts` et `textes_fts` (titre + notice).
- `STRUCT` : fixture en `niv="1"` seulement ; un article de section n’est que dans `STRUCTURE_TA`. Par prudence, seules les sections du niveau minimal sont gardées à la racine (testé sur un STRUCT fabriqué).

### Importeur (étape 4)
- `legiclone/importers/jorf.py` (copié de CASS) : dispatch par racine XML, `eli/` ignoré ; `TEXTELR` et `TEXTE_VERSION` font un UPSERT partiel de `textes` (`ON CONFLICT DO UPDATE` sur leurs seules colonnes).
- Lignes dépendantes remplacées par fichier : `sommaires` par `_source`, `versions_legi` par `jorf_id`, `liens` par `src_id`, `conteneurs_sommaires` par `conteneur`. Suppression selon le préfixe de l’identifiant.
- `versions_legi` : seuls les `LIEN_ART|LIEN_TXT` dont `@id` commence par `LEGI` ; `etat` vide pour les textes.
- HTML brut (espaces compris) ; `&lt;BR&gt;` échappé (majuscules) dans `RECT` ; `&#156;` dans `RECT`/`SM` → `fix_cp1252`.
- JO « JOCE » : `LIEN_TXT` directement sous `STRUCTURE_TXT`. Fixture : 58 textes, 207 articles, 3 sections, 3 JO, 989 liens, 75 versions LEGI.
- `import_jorf(db, tarballs, fts_path)` : base, index `lc_*` et plein texte (étape 5).

### Index (étape 5)
- `JORF_INDEXES` (14 index `lc_*`, exportés pour le store de l'étape 6) ; `lc_sommaires_root`/`_parent` et `lc_conteneurs_sommaires` incluent `position` (tri sans B-tree temporaire).
- **Index de suppression créés avec le schéma** (`_DELETE_INDEXES` : `_source`, `conteneur`, `jorf_id`, `src_id`) : sinon import global quadratique (un DELETE par fichier).
- FTS `jorf-fts.sqlite` : `articles_fts` (num, texte ; id, cid, nature et date_publi du texte parent) et `textes_fts` (titre = `titre_full` ou `titre`, texte = notice) ; `html_to_text`.
- Tests de plan sur une copie **sans `sqlite_stat1`** : avec les stats de la fixture (3 sections), SQLite préfère un SCAN.
- Fixture : une seule notice (`JORFTEXT000055160117`, delta) ; aucun texte sans article n'a de notice.


### Branchement (étape 6)
- Modèles « texte publié » (`models.py`) : `PublishedText`, `PublishedArticle`, `PublishedTocEntry`, `PublishedSection`, `Journal`/`JournalEntry`,
  `PublishedTextHit`/`PublishedArticleHit`, `LegiVersion` (état et vigueur lus dans LEGI seulement, `in_legi`, `legi_corpus_date`). Aucun champ d'état.
- `JorfStore` (`kind = "published"`) hérite de `BaseStore`, extrait de `DecisionStore` (ouverture, index, FTS). `Library` branche `jorf.legi` si LEGI est chargé.
- Section d'un article : via `sommaires.parent IN (sections du texte)` (pas d'index sur `element`). Articles hors sommaire : en fin de texte.
- Fixture : aucune version LEGI de `versions_legi` n'est dans la fixture LEGI → renvoi testé avec un faux store LEGI. Tous les textes du JO 2026 sont présents ;
  « absent du fonds » se teste sur le JO 2023.
- API `/api/jorf/…`, outils MCP `get_jorf_*`, `find_jorf_texts`, `get_journal`, `search_jorf_*`, `JORF_INSTRUCTIONS`.
- Web : routes `/jorf…` déclarées **avant** `/{fonds}` ; gabarits `_jorf.html` (macros), `jorf_home`, `jorf_text`, `jorf_article`, `journal(s)`.
  Lien interne seulement si la cible existe dans un fonds chargé (`_object_href`). ELI non affiché (test `REMOTE`). Recherche commune : `jorf-textes`, `jorf-articles`.
- CLI : `import jorf` ajouté, `JorfImportError` dans `_serve`.

### Procédure airgap (étape 7)
- `download_jorf` (`/JORF`), entrée `jorf` de `FONDS_SPECS`, `_sync`. Le bundle des fixtures devient `legiclone-bundle-20261129` (delta JORF).
- Les tests du fonds inconnu utilisaient `jorf` : remplacé par `inconnu`. `scripts/airgap-test.sh` contrôle `/api/jorf/corpus` et un texte ; validé sans réseau.

## Fichiers créés ou modifiés
- `docs/fonds/jorf.md`
- `scripts/make_jorf_fixture.py` (`--stats`, `--deltas`)
- `tests/fixtures/jorf_sample.txt`, `jorf_global_20261108-140000.tar.gz`, `JORF_20261129-002258.tar.gz`, section JORF de `tests/fixtures/README.md`
- `docs/adr/0009-jorf-textes-publies.md`, `docs/adr/README.md`, `docs/adr/0005-import-fonds-hors-legi.md`, `CLAUDE.md`
- section JORF de `docs/data-model.md`
- `legiclone/importers/jorf.py` (+ index et FTS), `tests/test_import_jorf.py` (+ section index et plein texte), `tests/conftest.py` (fixtures `jorf_import`, `jorf_db`),
  `tests/test_store_legi.py` (`test_legi_schema_confined` : fichiers JORF autorisés)
- `legiclone/models.py`, `legiclone/store/jorf.py`, `legiclone/store/decisions.py` (`BaseStore`), `legiclone/store/__init__.py`,
  `legiclone/api.py` (`jorf_router`), `legiclone/mcp.py` (`_jorf_tools`), `legiclone/web/__init__.py` + gabarits JORF, `home.html`, `search.html`,
  `legiclone/__main__.py`, `tests/test_jorf.py`, `tests/conftest.py` (`make_full_app(jorf=…)`), `README.md`, `CLAUDE.md`
- `legiclone/bundle.py`, `download_jorf` (`importers/jorf.py`), `_sync`, `tests/test_bundle.py`, `scripts/airgap-test.sh`, `docs/INSTALL.md`, ADR 0007
