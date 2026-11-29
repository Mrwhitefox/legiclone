# Fixtures de test

> **Source** : DILA, fonds LEGI (open data Légifrance), [Licence Ouverte 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence/).
> Extraits non modifiés des archives publiées par la DILA.

| Fichier | Contenu |
|---|---|
| `legi_global_20261108-140000.tar.gz` | Échantillon de l'archive globale `Freemium_legi_global_20261108-140000.tar.gz` : fichiers XML des identifiants listés dans `legi_sample_ids.txt`, avec leurs chemins et dates de modification d'origine |
| `LEGI_20261116-104909.tar.gz` | Delta DILA du 2026-11-16, appliqué après l'archive globale (test de l'import incrémental) |
| `legi_sample_ids.txt` | Liste commentée des identifiants de l'échantillon |

## Contenu de l'échantillon

- **Code civil** (`LEGITEXT000006070721`) : articles 1240 à 1244, toutes versions (de 1804 à aujourd'hui).
  L'art. 1242 a trois versions, dont une modification au 2025-06-25. Avant 2016, le n° 1240 désignait un autre article
  (paiement), situé dans une autre section.
  On y trouve aussi les sections qui contiennent ces articles et leurs ancêtres.
- **Loi n° 70-1208 du 23 décembre 1970** (TNC `JORFTEXT000000874448`) : 2 versions de texte, et des articles
  `ENTIEREMENT_MODIF` dont l'`etat` est NULL et les deux dates égales à `2999-01-01`.
- **Code pénal** (`LEGITEXT000006070719`) : art. 121-3, 3 versions (1994, 1996, 2000).
- **Ancien code pénal de 1810** (`LEGITEXT000006071029`) : texte `ABROGE`, homonyme du précédent (même titre « Code pénal ») ; art. 1.
- **Code du travail** (`LEGITEXT000006072050`) : numéros préfixés en partie législative et réglementaire (art. L1234-1,
  R1234-2 en 3 versions) et un article de l'ancienne numérotation abrogé à la recodification de 2008 (L122-14-1).
- **Constitution du 4 octobre 1958** (`LEGITEXT000006071194`) : art. 49, 3 versions.
- **Loi n° 96-542 du 19 juin 1996** : art. 19-2 à l'état `VIGUEUR_DIFF` (entrée en vigueur au 2029-01-01).
- **Arrêté du 30 décembre 1981** : art. 1, dont le texte contient un tableau HTML.
- **Décret n° 2023-588 du 11 juillet 2023** : art. 8, texte récent sans section.

## Régénérer l'échantillon

Après modification de `legi_sample_ids.txt` ou avec une nouvelle archive globale :

```sh
docker compose run --rm dev python scripts/make_legi_fixture.py
```

Le script choisit la dernière archive globale de `data/tarballs` (option `--archive` pour en préciser une autre).
Il échoue si un identifiant est introuvable. Il faut alors mettre à jour le nom du fichier dans `tests/conftest.py`.

# CONSTIT

> **Source** : DILA, fonds CONSTIT (décisions du Conseil constitutionnel), [Licence Ouverte 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence/).
> Extraits non modifiés des archives publiées par la DILA.

| Fichier | Contenu |
|---|---|
| `constit_global_20261108-140000.tar.gz` | Échantillon de l'archive globale `Freemium_constit_global_20261108-140000.tar.gz` : les 15 décisions listées dans `constit_sample.txt`, avec leurs chemins (`constit/global/CONS/TEXT/…/CONSTEXT….xml`) et dates de modification d'origine |
| `CONSTIT_20261123-213608.tar.gz` | Delta DILA du 2026-11-23, copié en entier (20 Ko), appliqué après l'archive globale |
| `constit_sample.txt` | Liste commentée de l'échantillon (numéro + nature, ou identifiant `CONSTEXT…`) |

## Contenu de l'échantillon

Un fichier XML par décision, identifiant `CONSTEXT…`. Dans le XML, `NUMERO` ne contient que le numéro (« 71-44 »),
la nature (`DC`, `QPC`…) est dans `NATURE`.

- **Natures courantes** : 71-44 DC (liberté d'association, 1971), 2023-849 DC (retraites, texte long),
  2010-1 QPC (première QPC), 2019-1 RIP, 2017-169 PDR, 91-166 L, 93-1615 AN, 81-31 ORGA, 59-1 FNR (1959).
- **Même numéro, natures différentes** : 61-1 AUTR (`CONSTEXT000017665181`) et 61-1 AR16 (`CONSTEXT000017665059`).
  Le numéro seul n'identifie donc pas une décision.
- **Même numéro et même nature, deux décisions** : 2022-5813 AN / (nature QPC), `CONSTEXT000046216504` et
  `CONSTEXT000047955984`. Seul l'identifiant DILA est unique.
- **Numéros composés** : 93-1205 ET AUTRES (AN), 2022-5786 R (AN, requête en contentieux électoral).
  Ailleurs dans le fonds : plages (« 2008-4509 À 2008-4514 »), listes (« 2017-5126/2017-5364/2018-5625 R »).
- **Entités doublement échappées** : les décisions du delta contiennent `&amp;nbsp;` (affiché « &nbsp; » si conservé),
  réparé à l'import (`fix_double_escaped_entities`).

## Régénérer l'échantillon

```sh
docker compose run --rm dev python scripts/make_constit_fixture.py          # échantillon + dernier delta
docker compose run --rm dev python scripts/make_constit_fixture.py --stats  # décompte par nature, avec exemples
```

Le script choisit la dernière archive globale et le dernier delta de `data/tarballs`, et échoue si une décision est introuvable.

# CASS

> **Source** : DILA, fonds CASS (décisions de la Cour de cassation publiées au bulletin, et du Tribunal des conflits),
> [Licence Ouverte 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence/).
> Extraits non modifiés des archives publiées par la DILA.

| Fichier | Contenu |
|---|---|
| `cass_global_20261108-140000.tar.gz` | Échantillon de l'archive globale `Freemium_cass_global_20261108-140000.tar.gz` : les 21 décisions listées dans `cass_sample.txt`, avec leurs chemins (`cass/global/<chambre>/JURI/TEXT/…/JURITEXT….xml`) et dates de modification d'origine |
| `CASS_20261125-221117.tar.gz` | Delta DILA du 2026-11-25, copié en entier (76 Ko, 23 décisions, aucune liste de suppression), appliqué après l'archive globale |
| `cass_sample.txt` | Liste commentée de l'échantillon (identifiants `JURITEXT…`) |

## Contenu de l'échantillon

Un fichier XML par décision, identifiant `JURITEXT…`. L'archive globale compte 145 421 décisions, toutes marquées
`PUBLI_BULL publie="oui"`. Le dossier de second niveau suit la chambre (`civile`, `sociale`, `criminelle`, `commerciale`).
Les autres formations et le Tribunal des conflits sont directement sous `cass/global/JURI`.
Dans le delta, les chemins sont préfixés par `<date>/juri/` : `20261125-221117/juri/cass/global/civile/JURI/…`.

- **Une décision par formation** : chambre sociale, 1re, 2e et 3e chambres civiles, commerciale, criminelle (1981),
  assemblée plénière, chambre mixte, avis (nature `AVIS`), ordonnance du premier président (nature `ORDONNANCE`),
  commission de réparation des détentions (numéro `6C-RD036`, `SOMMAIRE` vide).
- **Hors Cour de cassation et décisions anciennes** : Tribunal des conflits (`JURITEXT000019425557`, `FORMATION` vide,
  nature `AUTRES_DECISIONS`) ; chambres réunies, 1858, sans `NUMERO_AFFAIRE` ; une décision à `NATURE` vide.
- **Même numéro de pourvoi, plusieurs décisions** : 18-18542 (renvoi devant la CJUE en 2020, puis arrêt en 2022) et
  21-86418 (QPC en février 2023, puis arrêt en juillet 2023 avec 8 numéros de pourvoi). Seul l'identifiant DILA est unique.
- **Contenus et liens** : `CONTENU` vide (`JURITEXT000035625020`), `LIEN typelien="SUITE_PROCEDURALE"` vers un autre
  `JURITEXT` (`JURITEXT000021472282`), QPC renvoyée au Conseil constitutionnel (10-40056).

Ailleurs dans le fonds : `SOLUTION` en texte libre peu normalisé (« REJET », « REJET. », « REJET ; »…),
décisions remontant à 1800, contenus jusqu'à 1,1 Mo, HTML rare dans le contenu (`p`, `font`, `i`, `em`, `strong`).

## Régénérer l'échantillon

```sh
docker compose run --rm dev python scripts/make_cass_fixture.py          # échantillon + dernier delta
docker compose run --rm dev python scripts/make_cass_fixture.py --stats  # décompte par formation, nature, solution…, balises
```

Le script choisit la dernière archive globale et le dernier delta de `data/tarballs`, et échoue si une décision est introuvable.
Un delta de plus de 2 Mo est réduit à ses fichiers non XML et à ses 20 premiers XML.

# JADE

> **Source** : DILA, fonds JADE (décisions du Conseil d'État, des cours administratives d'appel, de quelques tribunaux
> administratifs et du Tribunal des conflits), [Licence Ouverte 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence/).
> Extraits non modifiés des archives publiées par la DILA.

| Fichier | Contenu |
|---|---|
| `jade_global_20261108-140000.tar.gz` | Échantillon de l'archive globale `Freemium_jade_global_20261108-140000.tar.gz` : les 23 décisions listées dans `jade_sample.txt`, avec leurs chemins (`jade/global/<publie\|inedit>/CETA/TEXT/…/CETATEXT….xml`) et dates de modification d'origine |
| `JADE_20261128-212330.tar.gz` | Delta DILA du 2026-11-28, copié en entier (288 Ko, 64 décisions dont 4 publiées, aucune liste de suppression, aucune décision commune avec l'échantillon global), appliqué après l'archive globale |
| `jade_sample.txt` | Liste commentée de l'échantillon (identifiants `CETATEXT…`) |

## Contenu de l'échantillon

Un fichier XML par décision, identifiant `CETATEXT…`, racine `TEXTE_JURI_ADMIN`. L'archive globale compte 573 525 décisions,
dont 61 200 sous `publie/` (publiées au Recueil Lebon ou mentionnées aux tables) et le reste sous `inedit/`. `PUBLI_RECUEIL` n'a pas d'attribut :
seul le chemin indique la publication. Dans le delta, les chemins sont préfixés par `<date>/` : `20261128-212330/jade/global/inedit/…`.

- **Conseil d'État** : juridiction écrite « CONSEIL D'ETAT » (anciennes) ou « CONSEIL D'ÉTAT » (récentes, avec ECLI) ;
  sous-sections réunies (« 4 / 1 SSR »), juge des référés, président de la section du contentieux, rectification d'erreur
  matérielle, décisions de 2020. `CETATEXT000008050846` a pour `DATE_DEC` la valeur bouche-trou `2999-01-01`.
- **Cours administratives d'appel** : forme longue (« COUR ADMINISTRATIVE D'APPEL DE VERSAILLES ») ou courte
  (« CAA DE MARSEILLE »), sans ville (`CETATEXT000027434813`), CAA de Toulouse (2022) ; `FORMATION` vide, `CONTENU` vide,
  un `LIEN typelien="CITATION"` (sans `id`), entités cp1252 et `&lt;br` échappé (`CETATEXT000007422412`).
- **Tribunal des conflits et tribunaux administratifs** : Tribunal des conflits (1873 et 1999) ; TA de Lyon sans numéro,
  TA de Nantes avec un numéro `91-1310` ou deux numéros.
- **Numéros de requête** : `NUMERO` regroupe parfois plusieurs requêtes en une chaîne (« 82263 82278 »,
  « 89PA02668 90PA00259 89PA02675 90PA00260 », « 63099 ! 58711 »), et le même numéro peut désigner deux décisions
  (`01PA03752` : `CETATEXT000007441907` et `CETATEXT000007443312`). Seul l'identifiant DILA est unique.

Ailleurs dans le fonds : 90 graphies de juridiction, 600 de formation, 238 de type de recours, `SOLUTION` vide à 84 %,
décisions remontant à 1870, contenus jusqu'à 382 000 caractères, HTML rare dans le contenu (`p`, `dispositif`, `em`, `strong`).

## Régénérer l'échantillon

```sh
docker compose run --rm dev python scripts/make_jade_fixture.py          # échantillon + dernier delta
docker compose run --rm dev python scripts/make_jade_fixture.py --stats  # décompte par juridiction, formation, type de recours…, balises
```

Le script choisit la dernière archive globale et le dernier delta de `data/tarballs`, et échoue si une décision est introuvable.
Un delta de plus de 2 Mo est réduit à ses fichiers non XML et à ses 20 premiers XML.

# JORF

> **Source** : DILA, fonds JORF (textes publiés au Journal officiel), [Licence Ouverte 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence/).
> Extraits non modifiés des archives publiées par la DILA.

| Fichier | Contenu |
|---|---|
| `jorf_global_20261108-140000.tar.gz` | Échantillon de l'archive globale `Freemium_jorf_global_20261108-140000.tar.gz` (126 fichiers, 48 Ko) : les 15 textes et 2 conteneurs listés dans `jorf_sample.txt`, avec leurs articles, sections et fichiers ELI, chemins et dates de modification d'origine |
| `JORF_20261129-002258.tar.gz` | Delta DILA du 2026-11-29, copié en entier (59 Ko : 52 textes, 128 articles, 7 sections, 6 conteneurs, aucun fichier ELI ni liste de suppression), appliqué après l'archive globale |
| `jorf_sample.txt` | Liste commentée de l'échantillon (identifiants `JORFTEXT…` et `JORFCONT…`) |

## Contenu de l'échantillon

L'archive globale compte 7,2 millions de fichiers XML, rangés **à plat** (contrairement à LEGI, les articles ne sont pas sous le dossier de leur texte) :
`jorf/global/texte/{version,struct}/JORF/TEXT/…/JORFTEXT….xml` (1,28 million de textes, racines `TEXTE_VERSION` et `TEXTELR`),
`article/JORF/ARTI/…` (2,87 millions, `ARTICLE`), `section_ta/JORF/SCTA/…` (197 000, `SECTION_TA`), `conteneur/JORF/CONT/…`
(32 000 JO, racine `JO`, `JORFCONT…`) et `eli/<nature>/<date>/<NOR>/jo/…/versions.xml` (1,5 million, racine `VERSIONS` ou `ID`).
Le texte parent d'un article ou d'une section se lit dans `CONTEXTE/TEXTE/@cid`. Dans le delta, les chemins sont préfixés par `<date>/`.

- **Textes récents avec articles** : `JORFTEXT000048424521`, `JORFTEXT000048424551` (article en tableau HTML),
  `JORFTEXT000048424562` (sections), chacun avec son `versions.xml` ELI.
- **Natures et dates** : loi des années 1910, directive européenne (NOR et NUM), décision, avis sans article, décret sans NOR,
  `DATE_TEXTE` = `2999-01-01` (`JORFTEXT000000879333`), `DATE_PUBLI` = `2999-01-01` (`JORFTEXT000000879112`).
- **Liens** : vers des articles LEGI (`JORFTEXT000000879177`), `CODIFICATION` (`JORFTEXT000000877840`),
  vers KALI (`JORFTEXT000000878230`, 79 fichiers, le plus gros texte de l'échantillon).
- **Encodage** : entité numérique cp1252 (`JORFTEXT000000328058`), `&lt;br` échappé (`JORFTEXT000000879168`). Entité doublement échappée (`&amp;quot;`), réparée à l'import.
- **Conteneurs** : un JO des années 2020 (`JORFCONT000048424516`, avec son ELI `eli/jo/2023/11/19/0268`)
  et un JO dont `DATE_PUBLI` vaut `2999-01-01` (`JORFCONT000000001679`).
- **ELI vide** : `eli/decret/2024/4/3/MENE2404306D/jo/article_d._531-5-1/versions.xml` fait 0 octet (une cinquantaine dans l'archive).

Ailleurs dans le fonds : `ETAT` toujours vide (textes et articles) et dates de vigueur des articles toujours `2999-01-01`
(le JORF publie les textes tels que parus ; l'état en vigueur relève de LEGI) ; 179 natures (ARRETE 57 %, DECRET, AVIS, DECISION…) ;
textes depuis le XIXᵉ siècle ; 304 000 textes sans article ; jusqu'à 6 491 articles par texte (`JORFTEXT000018442415`) ;
liens vers LEGI, KALI et CNIL ; HTML (`br`, `p`, `table`, `div`, `sup`, `font`…). Aucun des 40 deltas du 2026-11-08 au 2026-11-29
ne contient de liste de suppression.

## Régénérer l'échantillon

```sh
docker compose run --rm dev python scripts/make_jorf_fixture.py           # échantillon + dernier delta (≈ 30 min)
docker compose run --rm dev python scripts/make_jorf_fixture.py --stats   # décompte par racine, nature, dates, liens…, balises
docker compose run --rm dev python scripts/make_jorf_fixture.py --deltas  # fichiers non XML (listes de suppression) de chaque delta
```

Le script choisit la dernière archive globale et le dernier delta de `data/tarballs`, et échoue si un identifiant est introuvable.
Un delta de plus de 2 Mo est réduit à ses fichiers non XML et à ses 20 premiers XML.
