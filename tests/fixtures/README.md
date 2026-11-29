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
- **Numéros composés** : 93-1205 ET AUTRES (AN), 2022-5786 R (AN, rectification d'erreur matérielle).
  Ailleurs dans le fonds : plages (« 2008-4509 À 2008-4514 »), listes (« 2017-5126/2017-5364/2018-5625 R »).

## Régénérer l'échantillon

```sh
docker compose run --rm dev python scripts/make_constit_fixture.py          # échantillon + dernier delta
docker compose run --rm dev python scripts/make_constit_fixture.py --stats  # décompte par nature, avec exemples
```

Le script choisit la dernière archive globale et le dernier delta de `data/tarballs`, et échoue si une décision est introuvable.
