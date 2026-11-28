# ADR 0006 — Index et index plein texte construits après chaque import

- **Statut** : accepté
- **Date** : 2026-11-28

## Contexte
`docs/data-model.md` §6 relève que les requêtes de la v1 parcourent des tables entières. Un `EXPLAIN QUERY PLAN` sur le corpus du 2026-11-23 le confirme :

| Requête | Plan actuel |
|---|---|
| article à une date (`articles` par `cid, num, dates`) | `SCAN articles` (1,8 M lignes) |
| articles d'une section (`articles.section`) | `SCAN articles` |
| enfants d'une section (`sommaires.parent`) | `SCAN sommaires` (2,3 M lignes) |
| liens non inversés par cible (`liens.dst_id AND NOT _reversed`) | parcours complet de `liens_src_idx` (9 M lignes) |

Par ailleurs, aucun index plein texte n'existe. legi.py ne crée pas ces index, et chaque import (global ou delta) modifie les tables.

## Décision
- **Index B-tree propres à LegiClone**, préfixés `lc_` et créés dans `legi.sqlite` par `legiclone.importers.legi` après chaque passage de legi.py (`CREATE INDEX IF NOT EXISTS`, puis `ANALYZE`) :
  - `lc_articles_cid_num (cid, num, date_debut)` ;
  - `lc_articles_section (section)` ;
  - `lc_sommaires_parent (parent, debut)` ;
  - `lc_sommaires_root (cid, debut) WHERE parent IS NULL` : premier niveau du sommaire d'un texte, sans parcourir les racines de tous les textes ;
  - `lc_liens_dst (dst_id) WHERE NOT _reversed` ;
  - `lc_liens_src_reversed (src_id) WHERE _reversed` : liens dont l'objet est la source, mais enregistrés dans le fichier de l'autre objet ;
  - `lc_textes_versions_cid (cid, date_debut)` : version d'un texte à une date, titre d'un texte.

  - `lc_sommaires_element (element, debut)` : place d'une section dans l'arbre à une date, puis de ses sections parentes ;
  - `lc_textes_versions_codes (titre) WHERE nature = 'CODE'` : liste des codes, sans parcourir toutes les versions de textes.

  Ajoutés avec le noyau (2026-11-28) ; les deux derniers avec la page web (même jour). Un index partiel peut être parcouru en entier : il ne contient que ses propres lignes. Le noyau (`legiclone.store.legi`) refuse d'ouvrir une base à laquelle il manque un de ces index.

  Chaque index est validé par un test qui vérifie le plan de la requête correspondante (`EXPLAIN QUERY PLAN` sans `SCAN`). La liste évoluera avec les requêtes du noyau.
- **Index plein texte FTS5 dans un fichier séparé par fonds** (`legi-fts.sqlite`, …) :
  - table FTS5 avec le texte **nettoyé du HTML** (`bloc_textuel` et `nota` pour les articles, titres pour les textes) ;
  - colonnes non indexées (`UNINDEXED`) : identifiant, `cid`, `num`, état et dates, pour filtrer et afficher sans jointure ;
  - toutes les versions sont indexées, pour permettre la recherche à une date ou dans l'historique ;
  - tokenizer `unicode61 remove_diacritics 2` (ADR 0002).
- **Reconstruction complète** de l'index FTS à chaque import, dans un fichier temporaire, suivie d'un **basculement atomique** (`rename`). Les lecteurs ne voient jamais un index à moitié construit.
- L'index FTS enregistre la date du corpus à partir de laquelle il a été construit. L'application refuse de servir la recherche si cette date diffère de celle de la base.
- Les autres fonds (ADR 0005) suivent le même principe, avec leurs propres index.

## Alternatives écartées
- **Mise à jour incrémentale du FTS** à partir des deltas : il faudrait savoir précisément ce que legi.py a modifié, et les erreurs de synchronisation seraient silencieuses. La reconstruction complète est plus simple et vérifiable.
- **FTS5 à contenu externe** (`content=articles`) : l'index dépendrait des `rowid` de legi.py, qui ne sont pas garantis stables d'un import à l'autre. Il indexerait aussi le HTML brut au lieu du texte nettoyé.
- **Index FTS dans `legi.sqlite`** : la base grossirait, et le basculement atomique deviendrait impossible sans copier toute la base.
- **Ne pas indexer, accepter les parcours complets** : temps de réponse incompatibles avec un usage interactif ou par une IA.

## Conséquences
- L'import dure plus longtemps (création des index et reconstruction FTS), et il faut prévoir de l'espace disque pour le fichier temporaire.
- Le texte nettoyé est stocké en double (base + FTS). Ce coût disque est accepté en échange d'extraits (`snippet`) directement exploitables.
- Le nettoyage HTML est partagé entre l'affichage, l'IA et l'indexation (module du noyau), ce qui garantit que la recherche porte sur le texte présenté.
- **Mesures du 2026-11-28** (corpus du 2026-11-23, sans nouvelle archive à appliquer, conteneur `dev`) :
  - import complet `python -m legiclone import legi` : **17 min**, essentiellement la création des index et la reconstruction du FTS ;
  - `legi.sqlite` avec ses index `lc_*` : 5,4 Gio. `legi-fts.sqlite` : 3,3 Gio (1 835 392 articles, 155 057 textes) ;
  - article à une date, enfants d'une section, liens entrants : environ 1 ms, avec utilisation des index `lc_*` ;
  - recherche plein texte (20 premiers résultats) : 3 ms pour deux termes rares, **280 ms** pour un terme très fréquent (`responsabilite`).
    Ce temps reste acceptable, mais il faudra le surveiller quand les filtres seront ajoutés.
  - **Noyau `legiclone.store.legi`**, après ajout des index `lc_sommaires_root`, `lc_liens_src_reversed` et `lc_textes_versions_cid`
    (cache froid / chaud) : article à une date 1,5 / 0,2 ms ; sommaire racine du Code civil 2,5 / 0,1 ms (33 s sans index) ;
    liens de l'art. 1240 2,5 / 0,2 ms (10 s sans index) ; recherche d'articles `responsabilite` filtrée à une date 1,1 s / 82 ms.
