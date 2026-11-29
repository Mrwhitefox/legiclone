# Modèle de données

Une section par fonds (ADR 0005) : [LEGI](#legi--legisqlite) (§1 à 6), [CONSTIT](#constit--constitsqlite), [CASS](#cass--casssqlite), [JADE](#jade--jadesqlite), [JORF](#jorf--jorfsqlite).

# LEGI — `legi.sqlite`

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

# CONSTIT — `constit.sqlite`

> **Source** : DILA, fonds CONSTIT (décisions du Conseil constitutionnel, open data Légifrance), importé par
> `legiclone.importers.constit` (ADR 0005). Structure relevée sur les fixtures (`tests/fixtures/README.md`) :
> 15 décisions de l'archive globale du 2026-11-08 et le delta du 2026-11-23.
> **Volumétrie** (archive globale du 2026-11-08) : environ 7 400 décisions, dont 4 100 `AN`, 1 100 `QPC`, 950 `DC`.

## C1. Archives et XML

- **Une décision = un fichier** `constit/global/CONS/TEXT/00/00/17/66/72/CONSTEXT000017667265.xml`. Le chemin se déduit
  de l'identifiant. Dans un delta, le même chemin est précédé d'un dossier daté (`20261123-213608/constit/global/…`).
- Un fichier du delta **remplace en entier** la décision de même identifiant. Il n'y a pas de mise à jour partielle.
- **Suppressions** : aucune dans les archives observées. Par analogie avec LEGI, on attend un fichier
  `liste_suppression_constit.dat` (une ligne par chemin d'objet supprimé, identifiant en fin de chemin).
  *Hypothèse à confirmer* sur un vrai delta. En attendant, l'importeur la teste sur un delta synthétique.
- Racine `TEXTE_JURI_CONSTIT` :

```
TEXTE_JURI_CONSTIT
├── META
│   ├── META_COMMUN : ID, ANCIEN_ID, ORIGINE (= CONSTIT), URL, NATURE
│   └── META_SPEC
│       ├── META_JURI : TITRE, DATE_DEC, JURIDICTION, NUMERO, SOLUTION
│       └── META_JURI_CONSTIT : NOR, NATURE_QUALIFIEE, LOI_DEF (@date, @nor, @num), TITRE_JO, URL_CC, ECLI
└── TEXTE
    ├── BLOC_TEXTUEL/CONTENU   corps de la décision (HTML : <br/> seulement)
    ├── SAISINES/CONTENU       presque toujours vide (rempli pour 71-44 DC)
    └── OBSERVATIONS/CONTENU   toujours vide dans les fixtures
```

## C2. Identifiants

| Champ | Exemple | Remarque |
|---|---|---|
| `ID` | `CONSTEXT000017667265` | **seule clé unique** (`CONSTEXT` + 12 chiffres) |
| `NUMERO` | `93-1615`, `2022-5813 AN /`, `93-1205 et autres`, `2026-1230/1231` | **pas unique**, même avec la nature (voir C5) |
| `ECLI` | `ECLI:FR:CC:1993:93.1615.AN` | toujours présent, pas strictement normalisé |
| `NOR` | `CSCX9300985S` | vide pour les décisions anciennes |
| `ANCIEN_ID` | `CCO93AN01615` | souvent vide (toujours dans les décisions récentes) |

Aucun identifiant DILA d'un autre fonds (`LEGITEXT`, `JORFTEXT`…) dans les fichiers : la loi contrôlée n'est connue
que par `LOI_DEF/@num` (`2023-270`) et la publication au JO par `TITRE_JO`, en texte libre.

## C3. Schéma proposé

Schéma propre à LegiClone (pas de legi.py). Chaînes vides du XML → `NULL` ; `TITRE` débarrassé de ses espaces finaux.

```sql
CREATE TABLE decisions (
    id               TEXT PRIMARY KEY,  -- ID, CONSTEXT…
    nature           TEXT NOT NULL,     -- NATURE : DC, QPC, AN, SEN, L, PDR, ORGA, RIP…
    nature_qualifiee TEXT,              -- NATURE_QUALIFIEE
    numero           TEXT NOT NULL,     -- NUMERO, tel quel
    date_dec         TEXT NOT NULL,     -- DATE_DEC, AAAA-MM-JJ : la date de référence (ADR 0005)
    titre            TEXT,              -- TITRE
    juridiction      TEXT,              -- JURIDICTION (« Conseil constitutionnel »)
    solution         TEXT,              -- SOLUTION, NULL si vide
    ecli             TEXT,
    nor              TEXT,
    ancien_id        TEXT,
    titre_jo         TEXT,              -- référence de publication, texte libre
    url_cc           TEXT,              -- URL_CC, affichée comme référence (jamais appelée)
    loi_def_num      TEXT,              -- LOI_DEF/@num, NULL si vide
    loi_def_date     TEXT,              -- LOI_DEF/@date, NULL si 2999-01-01
    loi_def_nor      TEXT,              -- LOI_DEF/@nor, NULL si vide ou « SUPPRIME »
    contenu          TEXT NOT NULL,     -- BLOC_TEXTUEL/CONTENU, HTML brut (nettoyé à la lecture, legiclone.text)
    saisines         TEXT,              -- SAISINES/CONTENU, NULL si vide
    observations     TEXT,              -- OBSERVATIONS/CONTENU, NULL si vide
    _archive         TEXT NOT NULL,     -- archive DILA d'où vient la version actuelle
    _mtime           INTEGER NOT NULL   -- mtime du fichier XML dans l'archive
);
CREATE TABLE archives (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL);  -- archives déjà appliquées
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- meta : fonds = CONSTIT, last_update = AAAAMMJJ-HHMMSS de la dernière archive appliquée, schema_version = 1
```

**Index** (ADR 0006, `CREATE INDEX IF NOT EXISTS` puis `ANALYZE` après chaque import) :
- `lc_decisions_numero (numero, nature)` : recherche par numéro (« 2010-1 QPC ») ;
- `lc_decisions_date (date_dec)` : liste chronologique, filtres par période ;
- `lc_decisions_nature_date (nature, date_dec)` : liste par nature.

**Plein texte** : `constit-fts.sqlite`, reconstruit en entier à chaque import puis basculé par `rename` (ADR 0006) :

```sql
CREATE VIRTUAL TABLE decisions_fts USING fts5(
    titre, texte,                       -- texte = contenu nettoyé du HTML (+ saisines)
    id UNINDEXED, numero UNINDEXED, nature UNINDEXED, date_dec UNINDEXED, solution UNINDEXED,
    tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);  -- last_update, fts_schema_version
```

**Correspondance avec le modèle commun** (`legiclone.models.Document`) : `fonds = "CONSTIT"`, `id`, `kind = "decision"`,
`title = titre`, `nature`, `date = date_dec`, `corpus_date` tiré de `meta.last_update`. La spécialisation « décision »
ajoute juridiction, numéro, solution, ECLI, NOR, référence JO, loi contrôlée et texte. Ni état ni dates de vigueur.

## C4. Import

1. L'archive globale la plus récente (`*constit_global_AAAAMMJJ-HHMMSS.tar.gz`) **recrée la base** si elle est plus
   récente que `meta.last_update` (ou si la base n'existe pas).
2. Les deltas `CONSTIT_AAAAMMJJ-HHMMSS.tar.gz` plus récents que l'archive globale sont appliqués **dans l'ordre des dates**,
   chacun dans une transaction : `INSERT OR REPLACE` par `id`, puis les suppressions.
3. Une archive déjà présente dans `archives` est ignorée (**idempotence**). `meta.last_update` prend la date de la dernière archive.
4. Index `lc_*`, puis reconstruction de `constit-fts.sqlite`.

## C5. Pièges

- **Numéro non unique** : `61-1` existe en `AUTR` et en `AR16` ; `2022-5813 AN /` (nature `QPC`) correspond à deux fichiers
  (`CONSTEXT000046216504`, `CONSTEXT000047955984`), même date et même solution, mais ECLI et corps légèrement différents
  (probable republication par la DILA). On garde les deux : une recherche par numéro peut renvoyer **plusieurs** décisions.
- **Numéros composés** : `et autres`, `R` (requête en contentieux électoral, pas une rectification), `AN /`, listes
  `1230/1231`, plages `2008-4509 À 2008-4514`. On stocke le numéro tel quel. La recherche par numéro cherche l'égalité, puis le numéro en début de chaîne suivi d'un séparateur (espace, `/`)
  (`2010-1` ne doit pas trouver `2010-10`).
- **Nature dans le numéro** : certains numéros contiennent une autre nature (`2017-4977 QPC /` de nature `AN`).
  Il faut afficher numéro et nature tels que la DILA les donne, sans recomposer.
- **`LOI_DEF`** vaut presque toujours `date="2999-01-01" nor="SUPPRIME" num=""` : à traiter comme absent.
- **Champs vides** : `SOLUTION` (ORGA, PDR), `TITRE_JO`, `NOR`, `ANCIEN_ID`. Ne pas afficher de libellé vide.
- **HTML** : seulement des `<br/>` et `&amp;`. Le même nettoyage que LEGI (`legiclone.text.html_to_text`) suffit.
- **`URL_CC`** pointe vers le site du Conseil constitutionnel : référence affichée, jamais chargée (airgap).

# CASS — `cass.sqlite`

> **Source** : DILA, fonds CASS (arrêts de la Cour de cassation publiés au Bulletin et décisions du Tribunal des conflits,
> open data Légifrance), importé par `legiclone.importers.cass` (ADR 0005). Structure relevée sur les fixtures
> (`tests/fixtures/README.md`) et sur `make_cass_fixture.py --stats` : archive globale du 2026-11-08, delta du 2026-11-25.
> **Volumétrie** (archive globale du 2026-11-08) : 145 421 décisions, dont environ 700 du Tribunal des conflits.

## K1. Archives et XML

- **Une décision = un fichier** `cass/global/<chambre>/…/JURI/TEXT/…/JURITEXT….xml`, où `<chambre>` vaut
  `civile`, `sociale`, `criminelle` ou `commerciale`, et peut manquer (`cass/global/JURI/…`). On ne se sert pas du
  chemin : la formation vient du XML. Dans un delta, le chemin est précédé de `<AAAAMMJJ-HHMMSS>/juri/`.
- Un fichier du delta **remplace en entier** la décision de même identifiant, tables annexes comprises.
- **Suppressions** : aucune `liste_suppression_*.dat` observée. Format supposé identique à LEGI (*hypothèse à confirmer*),
  testé sur un delta synthétique comme pour CONSTIT.
- Racine `TEXTE_JURI_JUDI`, UTF-8, sans namespace :

```
TEXTE_JURI_JUDI
├── META
│   ├── META_COMMUN : ID, ANCIEN_ID, ORIGINE (= JURI), URL, NATURE
│   └── META_SPEC
│       ├── META_JURI : TITRE, DATE_DEC, JURIDICTION, NUMERO, SOLUTION
│       └── META_JURI_JUDI : NUMEROS_AFFAIRES/NUMERO_AFFAIRE*, PUBLI_BULL (@publie), FORMATION,
│                            FORM_DEC_ATT, DATE_DEC_ATT, SIEGE_APPEL, JURI_PREM, LIEU_PREM, DEMANDEUR,
│                            DEFENDEUR, PRESIDENT, AVOCAT_GL, AVOCATS, RAPPORTEUR, ECLI
├── TEXTE
│   ├── BLOC_TEXTUEL/CONTENU   corps de la décision (HTML : <br/>, <p> et <font> rares)
│   ├── SOMMAIRE               SCT (@ID, @TYPE) : titrage ; ANA (@ID) : analyse — texte brut, plusieurs de chaque
│   └── CITATION_JP/CONTENU    jurisprudence citée (HTML)
└── LIENS/LIEN*               @typelien CITATION (texte libre) ou SUITE_PROCEDURALE (@id JURITEXT, @datesignatexte)
```

## K2. Identifiants

| Champ | Exemple | Remarque |
|---|---|---|
| `ID` | `JURITEXT` + 12 chiffres | **seule clé unique**, seul préfixe observé |
| `NUMERO_AFFAIRE` | `07-21881`, `6C-RD036` | numéro de pourvoi, sans point ; 0 à 59 par décision ; **partagé** par plusieurs décisions (`18-18542`, `21-86418`) |
| `NUMERO` | `P2000653`, `T1704078` (TC) | numéro de registre, souvent vide |
| `ECLI` | `ECLI:FR:CCASS:AAAA:<code>`, `ECLI:FR:TC:AAAA:<num>` | souvent absent |
| `ANCIEN_ID` | `CX…X000` | vide ou ancien format : **non stocké** |

Le `TITRE` écrit les pourvois avec un point (`07-21.881`). Aucun identifiant d'un autre fonds dans les citations ;
les suites procédurales pointent vers d'autres `JURITEXT`.

## K3. Schéma proposé

Schéma propre à LegiClone. Chaînes vides du XML → `NULL`, espaces de début et de fin retirés. Les champs toujours vides
(`SIEGE_APPEL`, `JURI_PREM`, `LIEU_PREM`, `DEMANDEUR`, `DEFENDEUR`) et `PUBLI_BULL/@publie` (toujours `oui`) ne sont pas stockés.

```sql
CREATE TABLE decisions (
    id           TEXT PRIMARY KEY,  -- ID, JURITEXT…
    juridiction  TEXT,              -- JURIDICTION : « Cour de cassation », « Tribunal des conflits »
    formation    TEXT,              -- FORMATION : CHAMBRE_CIVILE_1, CHAMBRE_CRIMINELLE, ASSEMBLEE_PLENIERE… ; NULL si vide
    nature       TEXT,              -- NATURE : ARRET, ORDONNANCE, AVIS, AUTRES_DECISIONS ; NULL si vide
    numero       TEXT,              -- NUMERO (registre), NULL si vide
    date_dec     TEXT NOT NULL,     -- DATE_DEC, AAAA-MM-JJ : la date de référence (ADR 0005)
    titre        TEXT,
    solution     TEXT,              -- SOLUTION, valeur brute (casse et ponctuation non normalisées)
    ecli         TEXT,
    publi_bull   TEXT,              -- texte de PUBLI_BULL (« Bulletin 2009, I, n° 83 »), NULL si vide
    form_dec_att TEXT,              -- FORM_DEC_ATT, texte libre (juridiction de la décision attaquée)
    date_dec_att TEXT,              -- DATE_DEC_ATT, AAAA-MM-JJ ou NULL
    president    TEXT,
    avocat_gl    TEXT,
    avocats      TEXT,
    rapporteur   TEXT,
    contenu      TEXT,              -- BLOC_TEXTUEL/CONTENU, HTML (cp1252 corrigé, K5) ; NULL si vide
    citation_jp  TEXT,              -- CITATION_JP/CONTENU, HTML ; NULL si vide
    _archive     TEXT NOT NULL,
    _mtime       INTEGER NOT NULL
);
CREATE TABLE affaires (            -- pourvois (NUMEROS_AFFAIRES/NUMERO_AFFAIRE)
    decision_id TEXT NOT NULL,
    numero      TEXT NOT NULL,      -- tel que donné par la DILA (07-21881)
    PRIMARY KEY (decision_id, numero)
);
CREATE TABLE sommaires (           -- SOMMAIRE, dans l'ordre du XML
    decision_id TEXT NOT NULL,
    rang        INTEGER NOT NULL,
    balise      TEXT NOT NULL,      -- SCT (titrage) ou ANA (analyse)
    type        TEXT,               -- SCT/@TYPE
    sid         TEXT,               -- @ID
    texte       TEXT NOT NULL,
    PRIMARY KEY (decision_id, rang)
);
CREATE TABLE liens (               -- LIENS/LIEN, dans l'ordre du XML
    decision_id TEXT NOT NULL,
    rang        INTEGER NOT NULL,
    typelien    TEXT NOT NULL,      -- CITATION ou SUITE_PROCEDURALE
    cible_id    TEXT,               -- @id (JURITEXT…), NULL pour une citation
    date        TEXT,               -- @datesignatexte, NULL si absent
    texte       TEXT,               -- texte du lien (citation en clair)
    PRIMARY KEY (decision_id, rang)
);
CREATE TABLE archives (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- meta : fonds = CASS, last_update = AAAAMMJJ-HHMMSS de la dernière archive appliquée, schema_version = 1
```

**Index** (ADR 0006, après chaque import, puis `ANALYZE`) :
- `lc_decisions_date (date_dec)` ; `lc_decisions_juridiction_date (juridiction, date_dec)` ;
  `lc_decisions_formation_date (formation, date_dec)` : listes et filtres ;
- `lc_decisions_numero (numero)`, `lc_decisions_ecli (ecli)` : recherche par référence ;
- `lc_affaires_numero (numero)` : recherche par pourvoi ;
- `lc_liens_cible (cible_id)` : suites procédurales inverses (« décisions qui renvoient à celle-ci »).

**Plein texte** : `cass-fts.sqlite`, reconstruit en entier puis basculé par `rename` (ADR 0006) :

```sql
CREATE VIRTUAL TABLE decisions_fts USING fts5(
    titre, sommaire, texte,             -- sommaire = SCT + ANA ; texte = contenu nettoyé (+ citation_jp)
    id UNINDEXED, numero UNINDEXED, nature UNINDEXED, date_dec UNINDEXED, solution UNINDEXED,
    juridiction UNINDEXED, formation UNINDEXED,
    tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);  -- last_update, fts_schema_version
```

**Correspondance avec le modèle commun** : `fonds = "CASS"`, `id`, `kind = "decision"`, `title = titre`, `nature`,
`date = date_dec`, `corpus_date` tiré de `meta.last_update`. `legiclone.models.Decision` est commun aux fonds de décisions :
`nature` et `number` (ici le numéro de registre) peuvent être `None` ; les champs propres à un fonds ont une valeur par défaut.
CASS remplit `formation`, `case_numbers` (pourvois), `summary` (SCT + ANA, dans l'ordre), `bulletin`, `appealed_court`/`appealed_date`
(`FORM_DEC_ATT`, `DATE_DEC_ATT`), `president`, `advocate_general`, `lawyers`, `rapporteur`, `cited_case_law` (`CITATION_JP`),
`cited_texts` (textes des `CITATION`) et `related` (`RelatedDecision` : suites procédurales dans les deux sens,
`in_fonds` faux pour une cour d'appel). NOR, loi contrôlée et URL restent `None`.
Dans une liste (`DecisionHit`), `number` donne les pourvois (« 18-18542, 18-21814 »). Le web titre une décision CASS par son `titre` DILA.

## K4. Import

Même déroulé que C4 (globale la plus récente, deltas dans l'ordre, table `archives`, index puis plein texte).
Remplacer ou supprimer une décision, c'est la remplacer ou la supprimer dans `decisions`, `affaires`, `sommaires` et `liens`,
dans la même transaction.

## K5. Pièges

- **Pourvoi** : saisi `07-21.881` par l'utilisateur et dans le titre, stocké `07-21881`. La recherche retire points et
  espaces avant de comparer. Un pourvoi peut renvoyer **plusieurs** décisions, et une décision porter jusqu'à 59 pourvois.
- **Entités cp1252** : `&#133;`, `&#147;`, `&#148;`, `&#156;`… donnent des caractères de contrôle U+0080–U+009F.
  On les remappe **à l'import** via cp1252 (`…`, `“`, `”`, `œ`), dans une fonction de `legiclone.text`, sur tous les champs texte.
- **HTML** : `<br/>`, `<br clear="none"/>`, `<p>` et `<font>` rares, tabulations et NBSP : `html_to_text` à vérifier sur ces cas.
  Quelques `<br/>` doublement échappés (`&lt;br/&gt;` dans le XML, vu dans `CITATION_JP`) : rétablis en `<br/>` à l'import.
- **Champs vides** : `CONTENU` (2 929 décisions), `NATURE` (377), `FORMATION` (dont tout le Tribunal des conflits), `NUMERO`, `ECLI`.
  Ne pas afficher de libellé vide ; une décision sans contenu reste importée (titre et sommaire).
- **Taille** : `CONTENU` jusqu'à 1,1 Mo pour une décision : extraits FTS limités, pas de chargement en liste.
- **Dates** anciennes (dès 1858) : ne pas supposer de date minimale.
- **`SOLUTION`** et **`FORM_DEC_ATT`** en texte libre : afficher tels quels, sans filtre par valeur.
- **Citations** (`LIEN` de type `CITATION`) : texte libre sans identifiant, donc **aucun lien résolu vers LEGI**.

# JADE — `jade.sqlite`

> **Source** : DILA, fonds JADE (décisions de la juridiction administrative : Conseil d'État, cours administratives d'appel,
> tribunaux administratifs, Tribunal des conflits ; open data Légifrance), importé par `legiclone.importers.jade` (ADR 0005).
> Structure relevée sur les fixtures (`tests/fixtures/README.md`) et sur `make_jade_fixture.py --stats` :
> archive globale du 2026-11-08, delta du 2026-11-28.
> **Volumétrie** (archive globale du 2026-11-08) : 573 525 décisions, dont 61 200 publiées au Recueil Lebon.

## J1. Archives et XML

- **Une décision = un fichier** `jade/global/<publie|inedit>/CETA/TEXT/…/CETATEXT….xml`. Le dossier `publie` ou `inedit`
  est **la seule source** de l'information « publiée au Recueil » (`PUBLI_RECUEIL` n'a pas d'attribut). Dans un delta,
  le chemin est précédé de `<AAAAMMJJ-HHMMSS>/`.
- Un fichier du delta **remplace en entier** la décision de même identifiant, tables annexes comprises.
- **Suppressions** : aucune `liste_suppression_*.dat` observée. Format supposé identique à LEGI (*hypothèse à confirmer*),
  testé sur un delta synthétique comme pour CONSTIT et CASS.
- Racine `TEXTE_JURI_ADMIN`, UTF-8, sans namespace :

```
TEXTE_JURI_ADMIN
├── META
│   ├── META_COMMUN : ID, ANCIEN_ID, ORIGINE (= CETAT), URL, NATURE (= TEXTE)
│   └── META_SPEC
│       ├── META_JURI : TITRE, DATE_DEC, JURIDICTION, NUMERO, SOLUTION
│       └── META_JURI_ADMIN : PUBLI_RECUEIL, TYPE_REC, FORMATION, RAPPORTEUR, COMMISSAIRE_GVT,
│                             PRESIDENT, AVOCATS, DEMANDEUR, DEFENDEUR, ECLI
├── TEXTE
│   ├── BLOC_TEXTUEL/CONTENU   corps de la décision (HTML : <br/> seulement, souvent consécutifs ; <p> rares)
│   ├── SOMMAIRE               SCT (@ID, @TYPE="PRINCIPAL") : titrage ; ANA (@ID) : analyse
│   └── CITATION_JP/CONTENU    jurisprudence citée (HTML, <br/> parfois doublement échappé)
└── LIENS/LIEN*               @typelien CITATION uniquement (texte libre, sans @id ni @cidtexte)
```

## J2. Identifiants

| Champ | Exemple | Remarque |
|---|---|---|
| `ID` | `CETATEXT` + 12 chiffres | **seule clé unique**, = nom du fichier, seul préfixe observé |
| `NUMERO` | CE `519471`, CAA/TA `26NT02677`, TC `00012` | n° de requête ; vide (5 301), **multiple** dans une chaîne (« 89NT00873 89NT00876 », « 63099 ! 58711 ») ou **partagé** (`01PA03752`) |
| `ECLI` | `ECLI:FR:CECHR:AAAA:NUM.AAAAMMJJ` (`CECHR`, `CECHS`, `CEORD`, `CESSR`) | Conseil d'État seulement ; 42 182 décisions |
| `ANCIEN_ID` | `J0XLX…`, `JG_L_…`, `J4_L_…` | hétérogène : **non stocké** |

Aucun identifiant d'un autre fonds dans les citations, ni de décision attaquée (≠ CASS).

## J3. Schéma proposé

Schéma propre à LegiClone. Chaînes vides du XML → `NULL`, espaces de début et de fin retirés, `fix_cp1252` sur tous les champs texte.
Ne sont pas stockés : `NATURE` (toujours `TEXTE`), `ORIGINE`, `URL`, `ANCIEN_ID`, `DEMANDEUR` et `DEFENDEUR` (toujours vides),
les attributs de `LIEN` autres que `typelien` et `sens`.

```sql
CREATE TABLE decisions (
    id                TEXT PRIMARY KEY,  -- ID, CETATEXT…
    juridiction       TEXT,              -- forme normalisée (affichage), voir ci-dessous
    juridiction_brute TEXT,              -- JURIDICTION tel que donné par la DILA
    degre             TEXT,              -- CE, CAA, TA, TC ; NULL si la juridiction n'est pas reconnue
    formation         TEXT,              -- FORMATION, texte libre (600 valeurs) ; NULL si vide
    numero            TEXT,              -- NUMERO brut, NULL si vide
    date_dec          TEXT,              -- DATE_DEC, AAAA-MM-JJ ; NULL pour le bouche-trou 2999-01-01
    titre             TEXT,
    solution          TEXT,              -- SOLUTION, valeur brute (souvent vide)
    type_rec          TEXT,              -- TYPE_REC brut (« Excès de pouvoir », « Plein contentieux »…, casse variable)
    publie            INTEGER NOT NULL,  -- 1 si le chemin contient /publie/, 0 si /inedit/
    publi_recueil     TEXT,              -- PUBLI_RECUEIL : A, B, C, C+ ; NULL si vide
    ecli              TEXT,
    president         TEXT,
    rapporteur        TEXT,
    commissaire_gvt   TEXT,              -- COMMISSAIRE_GVT (rapporteur public)
    avocats           TEXT,
    contenu           TEXT,              -- BLOC_TEXTUEL/CONTENU, HTML ; NULL si vide
    citation_jp       TEXT,              -- CITATION_JP/CONTENU, HTML (&lt;br/&gt; rétabli) ; NULL si vide
    _archive          TEXT NOT NULL,
    _mtime            INTEGER NOT NULL
);
CREATE TABLE requetes (            -- NUMERO découpé en numéros de requête
    decision_id TEXT NOT NULL,
    numero      TEXT NOT NULL,      -- jeton de NUMERO (séparateurs : espaces, !, virgule, point-virgule), s'il contient un chiffre
    PRIMARY KEY (decision_id, numero)
);
CREATE TABLE sommaires (           -- SOMMAIRE, dans l'ordre du XML (même forme que CASS)
    decision_id TEXT NOT NULL,
    rang        INTEGER NOT NULL,
    balise      TEXT NOT NULL,      -- SCT (titrage) ou ANA (analyse)
    type        TEXT,               -- SCT/@TYPE
    sid         TEXT,               -- @ID
    texte       TEXT NOT NULL,
    PRIMARY KEY (decision_id, rang)
);
CREATE TABLE liens (               -- LIENS/LIEN, dans l'ordre du XML (même forme que CASS)
    decision_id TEXT NOT NULL,
    rang        INTEGER NOT NULL,
    typelien    TEXT NOT NULL,      -- CITATION (seule valeur observée)
    cible_id    TEXT,               -- toujours NULL
    date        TEXT,               -- toujours NULL
    texte       TEXT,               -- citation en clair
    PRIMARY KEY (decision_id, rang)
);
CREATE TABLE archives (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- meta : fonds = JADE, last_update = AAAAMMJJ-HHMMSS de la dernière archive appliquée, schema_version = 1
```

**Normalisation de la juridiction** (90 valeurs brutes, casse et accents variables) : comparaison en majuscules sans accents ;
`CONSEIL D'ETAT` → « Conseil d'État » (`CE`) ; `COUR ADMINISTRATIVE D'APPEL DE X` ou `CAA DE X` → « Cour administrative d'appel de X » (`CAA`) ;
`TRIBUNAL ADMINISTRATIF DE X` ou `TA DE X` → « Tribunal administratif de X » (`TA`) ; `TRIBUNAL DES CONFLITS` → « Tribunal des conflits » (`TC`).
`X` est remis en casse de titre. Valeur non reconnue : gardée telle quelle, `degre` NULL. La valeur brute reste dans `juridiction_brute`.

**Index** (ADR 0006, après chaque import, puis `ANALYZE`) :
- `lc_decisions_date (date_dec)` ; `lc_decisions_degre_date (degre, date_dec)` ;
  `lc_decisions_juridiction_date (juridiction, date_dec)` : listes et filtres ;
- `lc_decisions_numero (numero)`, `lc_decisions_ecli (ecli)` : recherche par référence ;
- `lc_requetes_numero (numero)` : recherche par n° de requête.
- Pas d'index sur `liens.cible_id` (toujours NULL).

**Plein texte** : `jade-fts.sqlite`, reconstruit en entier puis basculé par `rename` (ADR 0006) :

```sql
CREATE VIRTUAL TABLE decisions_fts USING fts5(
    titre, sommaire, texte,             -- sommaire = SCT + ANA ; texte = contenu nettoyé (+ citation_jp)
    id UNINDEXED, numero UNINDEXED, degre UNINDEXED, date_dec UNINDEXED, solution UNINDEXED,
    juridiction UNINDEXED, formation UNINDEXED,
    tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);  -- last_update, fts_schema_version
```

**Correspondance avec le modèle commun** : `fonds = "JADE"`, `id`, `kind = "decision"`, `title = titre`, `nature = None`,
`date = date_dec`, `corpus_date` tiré de `meta.last_update`. `Decision.date` (et `DecisionHit.date`) devra accepter `None`
(étape 6) : une date inconnue s'affiche « date inconnue » et se trie en dernier. `number` = `numero` brut,
`case_numbers` = requêtes ; `formation`, `summary` (SCT + ANA), `president`, `rapporteur`, `lawyers`, `cited_case_law`
(`CITATION_JP`), `cited_texts` (textes des `CITATION`) comme CASS. Champs propres à JADE : `type_rec`, `publie`,
`publi_recueil`, `commissaire_gvt`, `degre`. Pas de `related` (aucun lien entre décisions).

## J4. Import

Même déroulé que C4 et K4 (globale la plus récente, deltas dans l'ordre, table `archives`, index puis plein texte).
Remplacer ou supprimer une décision, c'est la remplacer ou la supprimer dans `decisions`, `requetes`, `sommaires` et `liens`,
dans la même transaction. `publie` se lit sur le chemin du fichier dans l'archive, pas dans le XML.

## J5. Pièges

- **Volume** : 573 525 XML (4 fois CASS) : import en flux, insertions par lots ; `CONTENU` jusqu'à 382 000 caractères.
- **Entités cp1252** (36 604 décisions) et **`&lt;br`** échappé (27 285) : mêmes corrections que CASS (`fix_cp1252`, `<br/>` rétabli).
  `&#143;`, sans équivalent cp1252, sert de tiret (« L.761&#143;1 ») : `fix_cp1252` le remplace par « - ».
- **Champs vides** : `CONTENU` (12 224), `SOMMAIRE` (234 246), `SOLUTION` (483 457), `TYPE_REC` (99 138), `FORMATION` (32 790),
  `NUMERO` (5 301). Ne pas afficher de libellé vide ; une décision sans contenu reste importée.
- **Dates** : dès 1870 ; bouche-trou `2999-01-01` (ex. `CETATEXT000008050846`) → NULL. Le `TITRE` écrit la date
  « du 6 décembre 2005 » ou « 27/11/2026 » : ne pas l'analyser, la date vient de `DATE_DEC`.
- **Texte libre** : `FORMATION`, `TYPE_REC`, `SOLUTION` affichés tels quels, sans filtre par valeur ; seuls `degre`
  et la juridiction normalisée servent de filtres.
- **`ANA`** contient des marqueurs de classement (`z39-02-005z`) : laissés tels quels à l'import.
- **Citations** (`LIEN` de type `CITATION`) : texte libre sans identifiant, donc **aucun lien résolu vers LEGI**.

# JORF — `jorf.sqlite`

> **Source** : DILA, fonds JORF (textes publiés au Journal officiel, open data Légifrance), importé par
> `legiclone.importers.jorf` (ADR 0005, 0009). Structure relevée sur les fixtures (`tests/fixtures/README.md`) :
> 15 textes et 2 JO de l'archive globale du 2026-11-08, et le delta du 2026-11-29.
> **Volumétrie** (archive globale du 2026-11-08) : 7,2 M de fichiers XML : 1,28 M textes, 2,87 M articles, 197 k sections,
> 32 k JO ; 179 natures (`ARRETE` 57 %).

Le JORF publie des **textes tels que parus**, sans consolidation : **ni état ni dates de vigueur** (ADR 0009).
La date de référence est la date de publication au JO. L'état en vigueur se lit dans LEGI, par la correspondance `versions_legi`.

## O1. Archives et XML

- **Arborescence à plat**, contrairement à LEGI : `jorf/global/article/JORF/ARTI/…/JORFARTI….xml`,
  `section_ta/JORF/SCTA/…`, `texte/struct/JORF/TEXT/…`, `texte/version/JORF/TEXT/…`, `conteneur/JORF/CONT/…`.
  Le texte parent ne se lit pas dans le chemin mais dans `CONTEXTE/TEXTE/@cid`. Dans un delta, chemins préfixés
  par un dossier daté (`20261129-002258/jorf/global/…`).
- Un fichier du delta **remplace en entier** l'objet de même identifiant.
- Dossier `eli/<nature>/<date>/<NOR>/jo/…/versions.xml` (1,5 M fichiers, certains vides) : correspondance ELI → identifiant,
  redondante avec `ID_ELI`. **Ignoré** à l'import.
- **Suppressions** : aucune dans les 40 deltas observés. Hypothèse, par analogie avec LEGI et CONSTIT :
  `liste_suppression_jorf.dat` (un chemin par ligne, identifiant en fin de chemin), testée sur un delta fabriqué.
- Racines :

```
ARTICLE        META/META_COMMUN (ID, NATURE…), META/META_SPEC/META_ARTICLE (NUM, TYPE, DATE_DEBUT/FIN = 2999), ID_ELI
               CONTEXTE/TEXTE (@cid, TITRE_TXT en double : JORF puis LEGI, TM sur un niveau)
               VERSIONS/VERSION/LIEN_ART   (version JORF etat="" + souvent version LEGIARTI avec etat LEGI)
               BLOC_TEXTUEL/CONTENU (HTML), LIENS (toujours vide)
SECTION_TA     ID (directement sous la racine), TITRE_TA, COMMENTAIRE, CONTEXTE/TEXTE/@cid,
               STRUCTURE_TA/LIEN_ART, LIEN_SECTION_TA
TEXTELR        META/META_SPEC/META_TEXTE_CHRONICLE (NOR, NUM, NUM_PARUTION, NUM_SEQUENCE, DATE_PUBLI, DATE_TEXTE, ORIGINE_PUBLI)
               VERSIONS/VERSION/LIEN_TXT, STRUCT (à plat : LIEN_ART ordonnés, LIEN_SECTION_TA@niv)
TEXTE_VERSION  META_TEXTE_VERSION (TITRE, TITREFULL, AUTORITE, MINISTERE, MCS_TXT, ID_ELI, DATE_DEBUT/FIN vides)
               NOTICE, VISAS, SIGNATAIRES, TP, ABRO, RECT, SM (HTML), LIENS/LIEN
JO             META/META_SPEC/META_CONTENEUR (TITRE, NUM, DATE_PUBLI), ID_ELI
               STRUCTURE_TXT/TM[@niv 1..4] imbriqués (TITRE_TM), feuilles LIEN_TXT (@idtxt, @titretxt)
```

## O2. Identifiants

| Préfixe | Objet | Remarque |
|---|---|---|
| `JORFTEXT…` | texte publié | `CID` = `ID` : une seule version par texte |
| `JORFARTI…` | article | rattaché au texte par `CONTEXTE/TEXTE/@cid` |
| `JORFSCTA…` | section | idem |
| `JORFCONT…` | numéro du Journal officiel (racine `JO`) | sommaire des textes publiés ce jour-là |
| `LEGITEXT…`, `LEGIARTI…` | version consolidée dans LEGI | cible de `VERSIONS` (table `versions_legi`) |

`NOR` absent pour 241 k textes, `NUM` pour 1,1 M textes et 1,4 M articles : l'identifiant DILA est la seule clé fiable.
`ID_ELI` est partiel (absent de nombreux objets).

## O3. Schéma proposé

Schéma propre à LegiClone. Chaînes vides → `NULL` ; `2999-01-01` → `NULL` ; HTML stocké brut, nettoyé à la lecture
(`legiclone.text`). Chaque table d'objets porte `_archive TEXT NOT NULL` (archive d'où vient la version actuelle) et
`_mtime INTEGER NOT NULL` (mtime du fichier XML), omis ci-dessous.

```sql
CREATE TABLE textes (                   -- TEXTELR + TEXTE_VERSION fusionnés (une seule version par texte)
    id            TEXT PRIMARY KEY,     -- JORFTEXT…
    nature        TEXT,                 -- ARRETE, DECRET, LOI, AVIS…
    num           TEXT,
    nor           TEXT,
    titre         TEXT,                 -- TITRE
    titre_full    TEXT,                 -- TITREFULL
    date_texte    TEXT,                 -- DATE_TEXTE (signature), NULL si 2999-01-01
    date_publi    TEXT,                 -- DATE_PUBLI : date de référence (ADR 0009), NULL si 2999-01-01
    num_parution  TEXT,
    num_sequence  TEXT,
    origine_publi TEXT,
    autorite      TEXT,
    ministere     TEXT,
    id_eli        TEXT,
    mcs_txt       TEXT,
    notice        TEXT,                 -- HTML
    visas         TEXT,                 -- HTML
    signataires   TEXT,                 -- HTML
    tp            TEXT,                 -- HTML
    abro          TEXT,                 -- HTML
    rect          TEXT,                 -- HTML
    sm            TEXT                  -- HTML
);
CREATE TABLE articles (
    id       TEXT PRIMARY KEY,          -- JORFARTI…
    cid      TEXT NOT NULL,             -- CONTEXTE/TEXTE/@cid
    num      TEXT,                      -- souvent NULL
    type     TEXT,                      -- AUTONOME | ENTIEREMENT_MODIF
    id_eli   TEXT,
    contenu  TEXT                       -- BLOC_TEXTUEL/CONTENU, HTML
);
CREATE TABLE sections (
    id          TEXT PRIMARY KEY,       -- JORFSCTA…
    cid         TEXT NOT NULL,
    titre       TEXT,                   -- TITRE_TA
    commentaire TEXT
);
CREATE TABLE sommaires (                -- arbre d'un texte, sans dates
    cid      TEXT NOT NULL,
    parent   TEXT,                      -- JORFSCTA parent, NULL = racine du texte
    element  TEXT NOT NULL,             -- JORFSCTA ou JORFARTI
    position INTEGER NOT NULL,          -- ordre parmi les enfants, à partir de 0
    niveau   INTEGER,                   -- @niv des LIEN_SECTION_TA
    num      TEXT,                      -- libellé court (@num)
    _source  TEXT NOT NULL              -- struct/<JORFTEXT> ou section_ta/<JORFSCTA> : lignes remplacées avec leur fichier
);
CREATE TABLE conteneurs (
    id         TEXT PRIMARY KEY,        -- JORFCONT…
    titre      TEXT,
    num        TEXT,
    date_publi TEXT,                    -- NULL si 2999-01-01 (conteneur « JOCE »)
    id_eli     TEXT
);
CREATE TABLE conteneurs_sommaires (     -- sommaire d'un JO : rubriques TM et textes LIEN_TXT
    conteneur       TEXT NOT NULL,
    position        INTEGER NOT NULL,   -- ordre de lecture dans le fichier
    parent_position INTEGER,            -- position de la rubrique parente, NULL au premier niveau
    niveau          INTEGER,            -- @niv de la rubrique
    titre           TEXT,               -- TITRE_TM (rubrique) ou @titretxt (texte)
    texte_id        TEXT                -- @idtxt pour un texte, NULL pour une rubrique
);
CREATE TABLE versions_legi (            -- correspondance JORF → LEGI (VERSIONS/VERSION/LIEN_*)
    jorf_id TEXT NOT NULL,              -- JORFTEXT ou JORFARTI
    legi_id TEXT NOT NULL,              -- LEGITEXT ou LEGIARTI
    etat    TEXT,                       -- instantané à l'export JORF : jamais présenté comme l'état actuel
    debut   TEXT,
    fin     TEXT,
    num     TEXT
);
CREATE TABLE liens (                    -- LIENS/LIEN des TEXTE_VERSION, tels quels (sans inversion à la legi.py)
    src_id       TEXT NOT NULL,         -- JORFTEXT du fichier
    typelien     TEXT,                  -- 52 valeurs (CITATION, MODIFIE, CODIFICATION…)
    sens         TEXT,                  -- source | cible
    dst_cid      TEXT,                  -- @cidtexte
    dst_id       TEXT,                  -- @id : JORF, LEGI, KALI, CNIL…
    dst_nor      TEXT,
    dst_num      TEXT,                  -- @num (article)
    dst_numtexte TEXT,
    dst_date     TEXT,                  -- @datesignatexte, NULL si 2999-01-01
    dst_nature   TEXT,
    dst_titre    TEXT                   -- texte de l'élément
);
CREATE TABLE archives (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- meta : fonds = JORF, last_update = AAAAMMJJ-HHMMSS de la dernière archive appliquée, schema_version = 1
```

**Index** (ADR 0006, `JORF_INDEXES` de `legiclone.importers.jorf`) :
`lc_articles_cid (cid)`, `lc_sections_cid (cid)`, `lc_sommaires_root (cid, position) WHERE parent IS NULL`,
`lc_sommaires_parent (parent, position)`, `lc_sommaires_source (_source)`, `lc_textes_nor (nor)`, `lc_textes_nature_num (nature, num)`,
`lc_textes_date_id (date_publi, id)`, `lc_conteneurs_date (date_publi)`, `lc_conteneurs_sommaires (conteneur, position)`,
`lc_conteneurs_texte (texte_id)`, `lc_versions_jorf (jorf_id)`, `lc_versions_legi (legi_id)`, `lc_liens_src (src_id)`.
Les quatre index des clés de lignes dépendantes (`lc_sommaires_source`, `lc_conteneurs_sommaires`, `lc_versions_jorf`, `lc_liens_src`)
sont créés **avec le schéma** : chaque fichier de l'archive globale supprime ses lignes dépendantes, et sans index chaque suppression
parcourrait toute la table. Les autres sont créés après l'import, suivis d'`ANALYZE`.

**Plein texte** : `jorf-fts.sqlite`, reconstruit en entier à chaque import puis basculé par `rename` (ADR 0006) :

```sql
CREATE VIRTUAL TABLE articles_fts USING fts5(
    num, texte,                         -- texte = contenu nettoyé du HTML
    id UNINDEXED, cid UNINDEXED, nature UNINDEXED, date_publi UNINDEXED,
    tokenize = 'unicode61 remove_diacritics 2'
);
CREATE VIRTUAL TABLE textes_fts USING fts5(
    titre, texte,                       -- titre_full ; texte = notice nettoyée (seul contenu des 304 k textes sans article)
    id UNINDEXED, nature UNINDEXED, nor UNINDEXED, date_publi UNINDEXED,
    tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);  -- last_update, fts_schema_version
```

**Correspondance avec le modèle commun** (`legiclone.models.Document`) : `fonds = "JORF"`, `id`, `kind = "texte"` ou `"article"`,
`title`, `nature`, `date = date_publi`, `corpus_date` tiré de `meta.last_update`. La spécialisation « texte publié » (ADR 0009)
ajoute date de signature, JO, NOR, numéro, ELI, sommaire, articles, liens et versions LEGI. Ni état ni dates de vigueur.

## O4. Import

1. L'archive globale la plus récente (`*jorf_global_AAAAMMJJ-HHMMSS.tar.gz`) **recrée la base** si elle est plus récente que
   `meta.last_update` (ou si la base n'existe pas).
2. Les deltas `JORF_AAAAMMJJ-HHMMSS.tar.gz` plus récents sont appliqués **dans l'ordre des dates**, chacun dans une transaction.
   Un fichier remplace son objet (`INSERT OR REPLACE`) **et ses lignes dépendantes**, supprimées d'abord :
   `sommaires` par `_source`, `liens` par `src_id`, `versions_legi` par `jorf_id`, `conteneurs_sommaires` par `conteneur`.
   `TEXTELR` et `TEXTE_VERSION` d'un même texte alimentent la même ligne de `textes` : chacun ne met à jour que ses colonnes.
3. Suppressions (hypothèse `liste_suppression_jorf.dat`) : l'objet et ses lignes dépendantes.
4. Idempotence par la table `archives` ; `meta.last_update` prend la date de la dernière archive.
5. Index `lc_*` restants et `ANALYZE`, puis reconstruction de `jorf-fts.sqlite` si sa date de corpus diffère de la base.

## O5. Pièges

- **Pas d'état ni de vigueur** (ADR 0009) : `ETAT` vide, `DATE_DEBUT`/`DATE_FIN` à `2999-01-01` ou vides. Ne pas les importer.
- **Sentinelles** : `DATE_TEXTE` = `2999-01-01` pour 196 k textes, `DATE_PUBLI` pour 685 textes et 3 JO, dont le conteneur
  « JOCE » (`JORFCONT000000001679`, sans numéro ni ELI). Stockées `NULL`, jamais affichées.
- **`TITRE_TXT` en double** dans `CONTEXTE/TEXTE` (JORF puis LEGI) : le titre vient de `TEXTE_VERSION`, pas du contexte.
- **`STRUCT` à plat** : un article placé dans une section n'apparaît que dans `STRUCTURE_TA` de cette section.
  La fixture n'a que des sections `niv="1"` ; par prudence, l'import ne garde à la racine que les sections du niveau le plus haut de `STRUCT`.
- **`etat` de `versions_legi`** : instantané à la date de l'export JORF. L'état affiché vient de `legi.sqlite` quand il est présent.
- **HTML** : `br, p, div, table/tr/td/th, sup, font` ; entités cp1252 (`&#156;`, à corriger par `fix_cp1252`), `&lt;br` échappé (rare),
  balises parasites `annotationia_…` (quelques fichiers) : le nettoyage doit les ignorer sans perdre leur texte.
- **Volumes** : jusqu'à 6 491 articles par texte ; 304 k textes sans article (seuls titre et notice) ; un JO peut lister plus de 100 textes.
- **Liens vers d'autres fonds** (LEGI, KALI, CNIL) : affichés avec leur titre ; lien interne seulement si la cible est dans un fonds présent.
