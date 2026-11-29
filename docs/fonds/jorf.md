# Fonds JORF : état de l'import

Type : textes versionnés. Fonds modèle : LEGI.

## Étapes
- [x] 1. Fixture
- [ ] 2. Exploration
- [ ] 3. Modèle de données
- [ ] 4. Importeur
- [ ] 5. Index
- [ ] 6. Branchement
- [ ] 7. Procédure airgap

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

## Fichiers créés ou modifiés
- `docs/fonds/jorf.md`
- `scripts/make_jorf_fixture.py` (`--stats`, `--deltas`)
- `tests/fixtures/jorf_sample.txt`, `jorf_global_20261108-140000.tar.gz`, `JORF_20261129-002258.tar.gz`, section JORF de `tests/fixtures/README.md`
