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

## Régénérer l'échantillon

Après modification de `legi_sample_ids.txt` ou avec une nouvelle archive globale :

```sh
docker compose run --rm dev python scripts/make_legi_fixture.py
```

Le script choisit la dernière archive globale de `data/tarballs` (option `--archive` pour en préciser une autre).
Il échoue si un identifiant est introuvable. Il faut alors mettre à jour le nom du fichier dans `tests/conftest.py`.
