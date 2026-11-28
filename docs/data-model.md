# Modèle de données de `legi.sqlite`

> **Source** : DILA, fonds LEGI (open data Légifrance), importé par [legi.py](https://github.com/Legilibre/legi.py) (`legi.tar2sqlite`).
> **Schéma** : `db_meta.schema_version = 6`. **Corpus documenté** : `db_meta.last_update = 20261123-213608`.
> Les volumes ci-dessous datent de ce corpus et changent à chaque mise à jour.

La base s'explore **uniquement par requêtes SQL ciblées**, en lecture seule, sans jamais lire le fichier lui-même :

```python
import sqlite3
db = sqlite3.connect("file:data/legi.sqlite?mode=ro", uri=True)
```

## 1. Identifiants DILA

| Préfixe | Objet | Où on le trouve |
|---|---|---|
| `LEGITEXT…` | une **version** de texte consolidé (ou un code entier) | `textes_versions.id`, `textes_structs.id`, `cid` des codes |
| `JORFTEXT…` | texte publié au JO | `cid` de la plupart des textes non codifiés (TNC) |
| `LEGISCTA…` | section (titre, livre, chapitre…) | `sections.id`, `sommaires.parent/element` |
| `LEGIARTI…` | une **version** d'article | `articles.id`, `sommaires.element` |
| `JORFARTI…`, `JORFSCTA…`, `JORFCONT…` | objets JORF hors LEGI | seulement comme cible dans `liens.dst_id` |

- **`id`** désigne une version précise. **`cid`** (identifiant « chronique ») désigne le texte, toutes versions confondues. Les tables de contenu portent toutes un `cid`, ce qui permet de rattacher chaque élément à son texte.
- Pour les **codes**, `cid` est un `LEGITEXT` égal à l'`id` du texte (exemple : Code civil `LEGITEXT000006070721`).
  Pour les **TNC**, `cid` est un `JORFTEXT`, et un même `cid` peut regrouper jusqu'à 13 versions `LEGITEXT`.
- Un article n'a pas d'identifiant stable d'une version à l'autre : chaque modification crée un nouveau `LEGIARTI`. L'historique d'un article se reconstitue par **`(cid, num)`** (voir §5).

## 2. Relations

```mermaid
erDiagram
    textes ||--o{ textes_versions : "texte_id"
    textes_versions ||--|| textes_structs : "id"
    textes_versions |o--o| textes_versions_brutes : "id"
    textes_versions ||--o{ sommaires : "cid"
    sommaires }o--|| sections : "element / parent"
    sommaires }o--|| articles : "element"
    sections ||--o{ articles : "section"
    sections ||--o{ sections : "parent"
    articles ||--o{ liens : "src_id / dst_id"
```

Aucune clé étrangère n'est déclarée en base, à part `textes_versions.texte_id → textes`. Les autres jointures reposent sur une convention.

## 3. Tables

Toutes les dates (type `day`) sont au format texte `AAAA-MM-JJ`. Les colonnes `dossier`, `cid` et `mtime` reviennent dans plusieurs tables :

- `dossier` : `code_en_vigueur`, `code_non_vigueur`, `TNC_en_vigueur`, `TNC_non_vigueur` (répertoire de l'archive DILA) ;
- `mtime` : horodatage Unix de la dernière modification du fichier XML source.

### `textes_versions` — métadonnées d'une version de texte (155 057 lignes)

| Colonne | Sens |
|---|---|
| `id` | `LEGITEXT…` (unique) |
| `cid` | texte chronique (`JORFTEXT` ou `LEGITEXT`) |
| `nature` | `ARRETE` 92 k, `DECRET` 57 k, `LOI` 3,7 k, `ORDONNANCE` 1,5 k, `LOI_ORGANIQUE`, `CODE` (111), `DELIBERATION`, `DECRET_LOI`, `ACCORD_FONCTION_PUBLIQUE`, `AVIS`, `DECISION`, `LOI_CONSTIT`, `CONSTITUTION`… |
| `titre`, `titrefull` | titre court, titre complet |
| `titrefull_s` | titre complet normalisé pour la recherche (indexé) |
| `etat` | `VIGUEUR`, `ABROGE`, `MODIFIE`, `PERIME`, `ABROGE_DIFF`, `ANNULE`, `VIGUEUR_DIFF`, `MODIFIE_MORT_NE` |
| `date_debut`, `date_fin` | période de vigueur de la version |
| `autorite`, `ministere`, `num`, `num_sequence`, `nor` | identification officielle |
| `date_publi`, `date_texte`, `derniere_modification` | dates de publication, de signature, de dernière modification |
| `origine_publi`, `page_deb_publi`, `page_fin_publi` | référence de publication au JO |
| `visas`, `signataires`, `tp`, `nota`, `abro`, `rect` | blocs HTML : visas, signataires, travaux préparatoires, notes, abrogation, rectificatif |
| `texte_id` | → `textes.id` (toujours renseigné) |

Index : `texte_id`, `titrefull_s`.

### `textes_structs` — structure d'une version de texte (155 057 lignes)

`id` (`LEGITEXT`), `versions` contient le **XML brut** de la liste des versions, par exemple
`<VERSION etat="ABROGE"><LIEN_TXT debut="…" fin="…" id="LEGITEXT…" num="…"/></VERSION>`.
Le contenu du sommaire, lui, se trouve dans `sommaires` (avec `_source = 'struct/<id>'`).

### `textes` — texte « factorisé » (150 085 lignes)

`id` entier, `nature`, `num`, unique sur `(nature, num)`. Cette table regroupe les versions d'un même texte officiel.
Les colonnes `nor` et `titrefull_s` ne servent que pendant la factorisation : elles sont **vides** dans la base.

### `textes_versions_brutes` + vue `textes_versions_brutes_view` (74 778 lignes)

legi.py normalise certains champs dans `textes_versions`. Cette table conserve les valeurs d'origine, et `bits` indique lesquelles :
1 `nature`, 2 `titre`, 4 `titrefull`, 8 `autorite`, 16 `num`, 32 `date_texte`.
La vue restitue les valeurs DILA d'origine. Pour un affichage normal, on utilise `textes_versions`.

### `sections` — sections de texte (248 683 lignes)

| Colonne | Sens |
|---|---|
| `id` | `LEGISCTA…` (unique) |
| `titre_ta` | intitulé, par exemple « Livre Ier : Des personnes » |
| `commentaire` | rarement renseigné (3,9 k lignes) |
| `parent` | section parente (renseignée sur 164 k lignes). Pour l'arborescence datée, utiliser `sommaires`. |

### `articles` — versions d'articles (1 835 392 lignes)

| Colonne | Sens |
|---|---|
| `id` | `LEGIARTI…` (unique) |
| `section` | section contenante (NULL pour 756 k articles, surtout des TNC sans sections) |
| `num` | numéro d'article (`1240`, `L. 121-1`…) |
| `etat` | `VIGUEUR` 687 k, `MODIFIE` 459 k, `ABROGE` 381 k, **NULL 243 k**, `PERIME`, `TRANSFERE`, `ABROGE_DIFF`, `VIGUEUR_DIFF`, `MODIFIE_MORT_NE`, `ANNULE`, `DISJOINT`, `DEPLACE` |
| `date_debut`, `date_fin` | période de vigueur |
| `type` | `AUTONOME` 1,58 M, `ENTIEREMENT_MODIF` 243 k, `PARTIELLEMENT_MODIF` 11 k |
| `bloc_textuel` | **texte de l'article, en HTML** (`<br/>`, `<p>`, tableaux…) |
| `nota` | note, en HTML |
| `cid` | texte de rattachement (147 k `JORFTEXT`, 3,5 k `LEGITEXT`) |

Pas d'index en dehors de l'unicité de `id` : une recherche sur `(cid, num)` parcourt toute la table.

### `sommaires` — arborescence datée (2 277 090 lignes)

| Colonne | Sens |
|---|---|
| `cid` | texte |
| `parent` | `LEGISCTA` parent, **NULL = racine du texte** |
| `element` | `LEGISCTA` (section) ou `LEGIARTI` (article) |
| `debut`, `fin`, `etat` | vigueur de l'élément **à cet endroit** de l'arbre (`etat` vaut `''` sur 247 k lignes) |
| `num` | libellé court (`Livre II`, `1240`) |
| `position` | ordre parmi les enfants (à partir de 0) |
| `_source` | `struct/<LEGITEXT>` (racine) ou `section_ta/<LEGISCTA>` (contenu d'une section). Interne à legi.py. |

Index : `(cid, num)`.

### `liens` — liens entre objets (9 039 798 lignes)

| Colonne | Sens |
|---|---|
| `src_id` | origine du lien |
| `dst_cid`, `dst_id`, `dst_titre` | cible : texte, objet, libellé (par exemple « Code civil - art. 1382 (M) ») |
| `typelien` | nature du lien (voir ci-dessous) |
| `_reversed` | indique de quel fichier XML provient la ligne (voir ci-dessous) |

**Sens de `_reversed`** (vérifié dans `legi/tar2sqlite.py`) : la DILA décrit chaque lien dans le fichier de l'un des deux objets, avec l'attribut `sens="source"` ou `sens="cible"`.

- `_reversed = 0` : le lien vient du fichier de `src_id` (`sens="source"`). `dst_cid` et `dst_titre` sont renseignés.
- `_reversed = 1` : le lien vient du fichier de `dst_id` (`sens="cible"`). legi.py a échangé `src_id` et `dst_id` pour que `src → dst` suive le sens réel du lien. `dst_cid` et `dst_titre` sont alors vides, et `typelien` est remplacé par sa forme passive (`CITATION` → `CITATION_R`, `MODIFIE` → `MODIFICATION`, etc.).

Une même relation peut donc figurer deux fois, une fois dans chaque sens. Les index partiels correspondent à ce découpage : `liens_src_idx (src_id) WHERE NOT _reversed` et `liens_dst_idx (dst_id) WHERE _reversed`.

Pour obtenir **tous les liens enregistrés dans le fichier d'un objet X**, on filtre ainsi :
`src_id = X AND NOT _reversed OR dst_id = X AND _reversed`.

Valeurs de `typelien`, par fréquence : `CITATION_R` 3,05 M, `CITATION` 2,10 M, `MODIFICATION`, `MODIFIE`, `ABROGATION`, `ABROGE`, `CONCORDANCE`, `CODIFICATION`, `CREATION`, `CREE`, `CONCORDE`, `TXT_SOURCE`, `TXT_SOURCE_R`, `SPEC_APPLI`, `CODIFIE`, `TXT_ASSOCIE`, `SPEC_APPLI_R`, `TXT_ASSOCIE_R`, `TRANSFERT`, `HISTO`, `TRANSFERE`, `APPLICATION`, `PEREMPTION`, `DEPLACE`, `DEPLACEMENT`, `PERIME`, `PILOTE_SUIVEUR(_R)`, `ANNULATION`, `RECTIFICATION`, `RATIFIE`, `RATIFICATION`, `TRANSPOSITION`, `DISJONCTION`, `DISJOINT`, `ANNULE`, `ETEND`… (40 valeurs au total).

### `duplicate_files` (15 654 lignes) et `db_meta`

- `duplicate_files` : fichiers XML qui existent à la fois dans `*_en_vigueur` et `*_non_vigueur`. Ils sont conservés ici (`data` = attributs en JSON) et ne sont pas importés dans les tables principales. `sous_dossier` vaut `article`, `section_ta`, `texte/struct` ou `texte/version`.
- `db_meta` : `schema_version`, `raw` (0 = données normalisées), `last_update` (date du dernier export DILA importé, **à afficher comme date du corpus**).

## 4. Conventions à connaître

- **`2999-01-01`** est une date sentinelle qui signifie « pas de fin de vigueur » (940 k articles ont cette `date_fin`). Elle apparaît parfois aussi en `date_debut`, par exemple pour les versions JORF dans `textes_structs.versions`. Il ne faut jamais l'afficher telle quelle.
- On trouve aussi des dates anciennes ou aberrantes (`0002-11-30`, `0881-10-09`) : à traiter comme des données brutes.
- Le texte est en **HTML** (`bloc_textuel`, `nota`, `visas`…). Il faut le nettoyer ou l'assainir avant de l'afficher ou de le transmettre à une IA.
- Les colonnes préfixées `_` (`_reversed`, `_source`) servent aux mises à jour incrémentales de legi.py. Elles ne doivent pas être exposées dans l'API.

## 5. Requêtes types

Toutes ces requêtes ont été testées sur le corpus du 2026-11-23.

**Article en vigueur à une date donnée** (art. 1240 du Code civil au 2020-01-01 → `LEGIARTI000032041571`) :

```sql
SELECT id, num, etat, date_debut, date_fin, bloc_textuel
  FROM articles
 WHERE cid = :cid AND num = :num
   AND date_debut <= :date AND date_fin > :date
 ORDER BY date_debut DESC LIMIT 1;
```

**Historique des versions d'un article** :

```sql
SELECT id, etat, date_debut, date_fin
  FROM articles WHERE cid = :cid AND num = :num ORDER BY date_debut;
```

**Premier niveau du sommaire d'un code, en vigueur** :

```sql
SELECT s.position, s.num, s.element, sec.titre_ta
  FROM sommaires s LEFT JOIN sections sec ON sec.id = s.element
 WHERE s.cid = :cid AND s.parent IS NULL AND s.fin = '2999-01-01'
 ORDER BY s.position;
```

Pour descendre dans l'arbre, on remplace `s.parent IS NULL` par `s.parent = :section_id`. Pour obtenir le sommaire à une date `D`, on remplace le filtre sur `fin` par `s.debut <= :D AND s.fin > :D`.

**Liens sortants et entrants d'un article** :

```sql
-- sortants (déclarés par l'article)
SELECT typelien, dst_cid, dst_id, dst_titre FROM liens WHERE src_id = :id AND NOT _reversed;
-- entrants (déclarés dans le fichier de l'article, sens « cible »)
SELECT typelien, src_id FROM liens WHERE dst_id = :id AND _reversed;
```

## 6. Points d'attention pour LegiClone

- **Performance** : `articles` n'a pas d'index sur `(cid, num)` ni sur `section`, et `liens` n'en a pas sur `dst_id` pour les liens non inversés. La lecture d'un article à une date, prévue pour la première version, passe aujourd'hui par un parcours complet de la table (`SCAN articles`). Il faudra proposer dans un ADR des index propres à LegiClone, à créer après chaque import.
- **`etat` NULL** sur 243 k articles de TNC (surtout de type `ENTIEREMENT_MODIF`) : dans ce cas, l'état se déduit des dates de vigueur.
  Attention : sur certains de ces articles, les **deux** dates valent `2999-01-01` (exemple : loi n° 70-1208, `JORFTEXT000000874448`,
  présente dans les fixtures). L'état ne peut alors pas être déduit et doit être présenté comme inconnu.
- **`cid` JORFTEXT** : pour un TNC, l'identifiant à présenter à l'utilisateur est celui du texte (`cid`). Le `LEGITEXT` d'une version précise s'obtient par `textes_versions` filtrée sur les dates.
- **Recherche plein texte** : aucun index FTS n'existe. Il faudra en construire un séparément (décision à prendre dans un ADR).
- **Traçabilité** : chaque réponse doit mentionner la source DILA et `db_meta.last_update`, et chaque résultat doit porter son `id`, son `etat` et ses dates de vigueur (`date_debut`, `date_fin`, avec la sentinelle masquée).
