# Fonds JADE : état de l'import

Type : décisions. Fonds modèle : CONSTIT (et CASS, plus récent : `DecisionStore`, réduction des deltas).

## Étapes
- [x] 1. Fixture
- [x] 2. Exploration
- [x] 3. Modèle de données
- [x] 4. Importeur
- [x] 5. Index
- [x] 6. Branchement
- [x] 7. Procédure airgap

## Décisions et faits établis
- `make_jade_fixture.py` copié de CASS : clé d'échantillon = identifiant ou `NUMERO` (n° de requête) ; `--stats` générique
  (racine XML, juridiction, formation, TYPE_REC, PUBLI_RECUEIL, entités cp1252, `&lt;br` échappé), 30 valeurs max par décompte.
- `--stats` sur `Freemium_jade_global_20261108-140000.tar.gz` : 573 525 XML, racine `TEXTE_JURI_ADMIN`, préfixe unique `CETATEXT`, ORIGINE `CETAT`, NATURE toujours `TEXTE`.
  Dossiers `jade/global/{publie,inedit}/CETA/TEXT/…` (61 200 publiées) : publication déduite du chemin, `PUBLI_RECUEIL` sans attribut.
- JURIDICTION : 90 valeurs non normalisées (« CONSEIL D'ETAT »/« D'ÉTAT », « COUR ADMINISTRATIVE D'APPEL DE X »/« CAA DE X », TA, Tribunal des conflits 1 846).
  FORMATION : 600 valeurs libres (vide 32 790). TYPE_REC : 238 valeurs (vide 99 138). SOLUTION vide pour 483 457.
- `NUMERO` toujours présent comme balise mais vide pour 5 301 ; peut contenir plusieurs requêtes en une chaîne (« 89NT00873 89NT00876 », « 63099 ! 58711 ») ; partagé (01PA03752).
- DATE_DEC dès 1870. ECLI : 42 182. SOMMAIRE vide 234 246 ; SCT 339 278, ANA 60 730.
- Pièges CASS présents : entités cp1252 (36 604), `&lt;br` échappé (27 285), CONTENU vide (12 224), jusqu'à 382 000 caractères. Balises rares : `p`, `dispositif`, `em`, `ano`…
- LIEN : uniquement `CITATION`, sans `id` ni `cidtexte`. Balises toujours présentes : COMMISSAIRE_GVT, PRESIDENT, RAPPORTEUR, AVOCATS, DEMANDEUR, DEFENDEUR (remplissage à voir).
- Fixtures : 23 décisions (global, 20 publiées, 3 inédites) + delta `JADE_20261128-212330` copié en entier (64 décisions, préfixe `<date>/jade/global/…`, pas de liste de suppression), sans recouvrement.
- DATE_DEC bouche-trou `2999-01-01` (CETATEXT000008050846). Décisions sans `p`/`dispositif` dans l'échantillon (identifiants inconnus).
- Exploration (87 XML de la fixture) — structure : `META_COMMUN` (ID, ANCIEN_ID, ORIGINE, URL, NATURE) ; `META_JURI` (TITRE, DATE_DEC, JURIDICTION, NUMERO, SOLUTION) ;
  `META_JURI_ADMIN` (PUBLI_RECUEIL, TYPE_REC, FORMATION, RAPPORTEUR, COMMISSAIRE_GVT, PRESIDENT, AVOCATS, ECLI) ; `TEXTE/BLOC_TEXTUEL/CONTENU` ;
  `TEXTE/SOMMAIRE` (`SCT@ID TYPE="PRINCIPAL"`, `ANA@ID`) ; `TEXTE/CITATION_JP/CONTENU` ; `LIENS/LIEN`.
- ID = nom du fichier. ANCIEN_ID hétérogène (`J0XLX…`, `JG_L_…`, `J4_L_…`, valeurs de test) : inutilisable.
- ECLI `ECLI:FR:CECHR|CECHS|CEORD|CESSR:AAAA:NUM.AAAAMMJJ`, Conseil d'État seulement. NUMERO formats CE `519471`, CAA/TA `26NT02677`, TC `00012`.
- Toujours vides : DEMANDEUR, DEFENDEUR, attributs de LIEN autres que `sens`/`typelien` : ne pas stocker. Pas de décision attaquée ni SIEGE_APPEL (≠ CASS).
- Seule date : DATE_DEC `AAAA-MM-JJ` (`2999-01-01` → NULL ; 1873 réel). TITRE écrit la date « du 6 décembre 2005 » ou « 27/11/2026 ».
- HTML : CONTENU ne contient que `<br/>` (pas de `<p>`, beaucoup de `<br/>` consécutifs) ; `&lt;br/&gt;` doublement échappé dans CITATION_JP ; cp1252 → `fix_cp1252`.
- PUBLI_RECUEIL : `A`, `B`, `C`, `C+`. TYPE_REC (casse variable) et JURIDICTION à normaliser ou non (étape 3). ANA contient des marqueurs `z39-02-005z`.
- Delta : aucun `liste_suppression*`, aucun ID commun avec le global → mise à jour et suppression à tester par construction (étape 4).
- Modèle (étape 3, `docs/data-model.md` J1–J5) : `date_dec` nullable (2999 → NULL, `Decision.date` optionnelle à l'étape 6) ;
  `juridiction` normalisée + `juridiction_brute` + `degre` (CE/CAA/TA/TC) ; `publie` lu sur le chemin ; table `requetes` (NUMERO découpé) ;
  `sommaires`/`liens` de même forme que CASS ; pas de `nature`, `related`, ni index `liens.cible_id`.
- Importeur (étape 4, `importers/jade.py`, copie de CASS) : `import_jade(db_path, tarballs_dir)` **sans** `fts_path` ni index ;
  l'étape 5 ajoute `fts_path`, `JADE_INDEXES`, `create_indexes`, `build_fts` (+ `_missing_indexes`) et met à jour `jade_import` (conftest).
- Seul `ID` obligatoire ; `normalize_juridiction` et `split_numero` publics (testés en paramétrique). Fixture : 14 valeurs brutes, toutes reconnues.
- CONTENU vide fréquent sur les décisions anciennes (6 sur 10 du CE/TC de l'échantillon) : normal.
- `&#143;` (octet sans équivalent cp1252) sert de tiret (« L.761&#143;1 », CETATEXT000007441907) : `fix_cp1252` le remplace par « - » (tous fonds).
- Test cp1252 en Python (regex hors octets non définis) : le `GLOB '*[\u0080-\u009f]*'` de SQLite donne des faux positifs.
- Index (étape 5) : `JADE_INDEXES` = J3 (date, degre+date, juridiction+date, numero, ecli, `requetes.numero`) ; FTS `jade-fts.sqlite` copié de CASS, `degre` à la place de `nature`.
  `import_jade(db_path, tarballs_dir, fts_path)` ; `jade_import` renvoie `(db_path, fts_path, corpus)`. `test_legi_schema_confined` autorise `importers/jade.py` et `store/jade.py`.

- Branchement (étape 6) : `JadeStore(DecisionStore)`, `titled`. Le filtre générique `nature` = **degré** (CE/CAA/TA/TC) ;
  `Decision.nature` = None, `DecisionHit.nature` = degré. Nouveaux attributs de `DecisionStore` : `nature_label` (« Degré »),
  `case_label` (« requête ») pour le web. `Decision.date`/`DecisionHit.date` optionnelles (« date inconnue », triées en dernier).
  Champs JADE de `Decision` : `degree`, `appeal_type`, `published`, `recueil`, `public_rapporteur`. Une inédite a souvent `recueil` = C.
  `decisions_by_number` : ECLI, requête (espaces retirés, majuscules), puis NUMERO brut. À date égale : id croissant.
  CLI `import jade` ajoutée ; `JadeImportError` à ajouter à `import bundle` à l'étape 7.
- Airgap (étape 7) : `download_jade` (`/JADE`), entrée `jade` de `FONDS_SPECS` (globale `(?:.+_)?jade_global_`, delta `JADE_`), `_sync`, `_serve`.
  Le bundle des fixtures devient `legiclone-bundle-20261128` (delta JADE le plus récent).

## Fichiers créés ou modifiés
- `scripts/make_jade_fixture.py`, `tests/fixtures/jade_sample.txt`, `tests/fixtures/jade_global_20261108-140000.tar.gz`, `tests/fixtures/JADE_20261128-212330.tar.gz`
- `tests/fixtures/README.md` (section JADE)
- `docs/data-model.md` (section JADE)
- `legiclone/importers/jade.py`, `tests/test_import_jade.py`, `tests/conftest.py` (`JADE_*_ARCHIVE`, `jade_import`, `jade_db`)
- `tests/test_store_legi.py` (exception `test_legi_schema_confined`)
- `legiclone/store/jade.py`, `tests/test_jade.py` ; `store/__init__.py`, `store/decisions.py`, `models.py`, `api.py`, `mcp.py`,
  `web/__init__.py`, gabarits `decision.html`, `decisions.html`, `_macros.html`, `__main__.py` (`import jade`),
  `tests/conftest.py` (`make_full_app(jade=True)`), `README.md`, `CLAUDE.md`
- Étape 7 : `importers/jade.py` (`download_jade`), `bundle.py`, `__main__.py`, `tests/test_bundle.py`, `scripts/airgap-test.sh`,
  `docs/INSTALL.md`, ADR 0007
