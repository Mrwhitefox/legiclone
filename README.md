# LegiClone

[![CI](https://github.com/Mrwhitefox/legiclone/actions/workflows/ci.yml/badge.svg)](https://github.com/Mrwhitefox/legiclone/actions/workflows/ci.yml)
[![Deltas DILA](https://github.com/Mrwhitefox/legiclone/actions/workflows/nightly.yml/badge.svg)](https://github.com/Mrwhitefox/legiclone/actions/workflows/nightly.yml)

Miroir hors ligne des fonds open data de Légifrance (DILA), conçu pour être déployé en environnement airgappé avec Docker.

- Une interface web pour consulter les textes et les décisions.
- Une API REST et un serveur MCP pour les outils d'IA.

Fonds disponibles : LEGI, JORF, CASS, JADE et CONSTIT. Feuille de route : [docs/ROADMAP.md](docs/ROADMAP.md).

## Données

Les données proviennent de l'open data de la DILA (Licence Ouverte 2.0). Elles ne sont pas stockées dans ce dépôt :
chaque déploiement les télécharge depuis la DILA (côté connecté) puis les transfère dans l'environnement airgappé.

## Installation hors ligne

Voir [docs/INSTALL.md](docs/INSTALL.md). En résumé :
- côté connecté : `scripts/airgap-export.sh` (image Docker) et `docker compose --profile connected run --rm sync` (bundle signé des archives DILA) ;
- côté airgappé : `docker load`, `docker compose --profile airgap run --rm import bundle /bundles/…`, puis `docker compose up -d app`.

## API REST

`python -m legiclone serve` (options `--data-dir`, `--db`, `--fts`, `--host`, `--port`) sert l'API (`/api/<fonds>/…`), le serveur MCP (`/mcp`) et le site web (`/`) sur `http://127.0.0.1:8000`.
Il ouvre chaque fonds dont la base `<fonds>.sqlite` (et l'index `<fonds>-fts.sqlite`) est présente dans le répertoire de données (ADR 0008) .
Les pages web d'un fonds sont préfixées de même (`/legi/textes/{cid}`, `/legi/articles/{LEGIARTI…}`, `/jorf` (recherche par NOR, numéro, nature, date), `/jorf/textes/{JORFTEXT…}`, `/jorf/articles/{JORFARTI…}`, `/jorf/jo/{JORFCONT…}`, `/constit/decisions/{CONSTEXT…}`, `/constit/decisions?numero=`, `/cass/decisions/{JURITEXT…}`, `/cass/decisions?numero=`, `/jade/decisions/{CETATEXT…}`, `/jade/decisions?numero=`) ; les anciennes URL sans préfixe redirigent (301).
Toute réponse d'un fonds est une enveloppe `{"fonds", "source", "corpus_date", "data"}` (ou `"error"` en cas d'erreur), avec la date du corpus **de ce fonds**.
Hors d'un fonds (`/api/corpus`, route inconnue), chaque fonds chargé est cité avec sa source et sa date (`"data"` ou `"corpora"`).
Le schéma OpenAPI est servi sur `/api/openapi.json`. Swagger UI et ReDoc sont désactivés, car ils chargent leurs ressources depuis un CDN.

| Route | Usage |
|---|---|
| `GET /api/corpus` | fonds chargés : source, date du corpus, disponibilité de la recherche |
| `GET /api/{fonds}/documents/{id}` | résumé commun d'un document (fonds, type, titre, nature, date de référence) |
| `GET /api/legi/corpus` | corpus LEGI chargé, date, disponibilité de la recherche |
| `GET /api/legi/texts/{cid}/articles/{num}?date=` | article en vigueur à une date (défaut : aujourd'hui) |
| `GET /api/legi/texts/{cid}/articles/{num}/history` | toutes les versions d'un article |
| `GET /api/legi/articles/{LEGIARTI…}` | version d'article par identifiant |
| `GET /api/legi/texts/{cid}?date=` | version d'un texte en vigueur à une date |
| `GET /api/legi/text-versions/{LEGITEXT…}` | version de texte par identifiant |
| `GET /api/legi/texts/{cid}/toc?date=&parent=` | sommaire à une date, niveau par niveau |
| `GET /api/legi/links/{id}` | liens d'un article ou d'un texte (cite, modifie, abroge…) |
| `GET /api/legi/search/articles?q=&cid=&nature=&validity=&state=&date=&date_from=&date_to=&sort=&limit=&offset=` | recherche plein texte dans les articles |
| `GET /api/legi/search/texts?q=&nature=&validity=&state=&date=&date_from=&date_to=&sort=&limit=&offset=` | recherche dans les titres des textes |
| `GET /api/jorf/corpus` | corpus JORF (Journal officiel) chargé, date, disponibilité de la recherche |
| `GET /api/jorf/texts/{JORFTEXT…}` | texte publié : nature, NOR, signature, publication, JO, visas, signataires, version consolidée LEGI |
| `GET /api/jorf/texts?nor=&num=&nature=&date=&limit=&offset=` | textes par NOR, numéro, nature ou date de publication ; sans critère, les derniers publiés |
| `GET /api/jorf/texts/{JORFTEXT…}/toc?parent=` | sommaire, niveau par niveau |
| `GET /api/jorf/texts/{JORFTEXT…}/articles?section=&limit=&offset=` | articles dans l'ordre de lecture, avec leur texte |
| `GET /api/jorf/articles/{JORFARTI…}`, `/api/jorf/sections/{JORFSCTA…}` | article, section avec ses sections parentes |
| `GET /api/jorf/links/{JORFTEXT…}` | liens déclarés par un texte |
| `GET /api/jorf/journals?date=&limit=&offset=`, `/api/jorf/journals/{JORFCONT…}` | numéros du JO, sommaire d'un numéro |
| `GET /api/jorf/search/texts?q=&nature=&date_from=&date_to=&sort=`, `/api/jorf/search/articles?q=&cid=&nature=&date_from=&date_to=&sort=` | recherche plein texte (titres et notices ; articles) |
| `GET /api/constit/corpus` | corpus CONSTIT chargé, date, disponibilité de la recherche |
| `GET /api/constit/decisions/{CONSTEXT…}` | décision : numéro, nature, date, solution, ECLI, loi contrôlée, texte |
| `GET /api/constit/decisions?numero=&nature=` | décisions portant un numéro (« 2010-1 », « 2010-1 QPC ») ; un numéro n'est pas unique |
| `GET /api/constit/decisions?nature=&limit=&offset=` | décisions les plus récentes, par nature |
| `GET /api/constit/search?q=&nature=&date_from=&date_to=&sort=&limit=&offset=` | recherche plein texte dans les décisions |
| `GET /api/<fonds>/filters` (constit, cass, jade) | valeurs acceptées par les filtres `nature`, `court` et `formation` |
| `GET /api/cass/corpus` | corpus CASS chargé, date, disponibilité de la recherche |
| `GET /api/cass/decisions/{JURITEXT…}` | décision : juridiction, formation, date, pourvois, solution, ECLI, Bulletin, sommaire, texte, suites procédurales |
| `GET /api/cass/decisions?numero=&nature=` | décisions par pourvoi (« 07-21.881 » ou « 07-21881 »), ECLI ou numéro de registre ; un pourvoi peut être jugé deux fois |
| `GET /api/cass/decisions?nature=&limit=&offset=` | décisions les plus récentes, par nature (ARRET, AVIS…) |
| `GET /api/cass/search?q=&nature=&court=&formation=&date_from=&date_to=&sort=&limit=&offset=` | recherche plein texte (titre, sommaire, texte) |
| `GET /api/jade/corpus` | corpus JADE (juridiction administrative) chargé, date, disponibilité de la recherche |
| `GET /api/jade/decisions/{CETATEXT…}` | décision : juridiction, degré, formation, date (parfois inconnue), requêtes, solution, ECLI, Recueil Lebon, type de recours, sommaire, texte |
| `GET /api/jade/decisions?numero=&nature=` | décisions par n° de requête (« 519471 », « 26NT02677 »), ECLI ou NUMERO brut ; une requête peut être partagée |
| `GET /api/jade/decisions?nature=&limit=&offset=` | décisions les plus récentes, par degré (`nature` = CE, CAA, TA, TC) |
| `GET /api/jade/search?q=&nature=&court=&formation=&date_from=&date_to=&sort=&limit=&offset=` | recherche plein texte (titre, sommaire, texte) |

Une décision n'a ni état ni dates de vigueur : elle porte la date de la décision (ADR 0005).
Un texte JORF non plus : il porte sa date de publication ; l'état et la vigueur de sa version consolidée (`legi`) sont lus dans LEGI
si ce fonds est chargé, avec sa date de corpus (`legi_corpus_date`, ADR 0009).

Codes d'erreur : 404 (introuvable), 422 (paramètre ou date invalide), 503 (index plein texte absent ou périmé).

## Serveur MCP

Le même processus sert le serveur MCP sur `http://127.0.0.1:8000/mcp` (transport *Streamable HTTP*, sans session, réponses JSON).
La page `/aide/mcp` du site (lien « Utiliser avec une IA (MCP) » en pied de page) donne l'adresse exacte du serveur,
la configuration de Claude Code, de Claude Desktop et des autres clients, et la liste des outils exposés.
Exemple de configuration d'un client MCP :

```json
{ "mcpServers": { "lexpresso": { "type": "http", "url": "http://127.0.0.1:8000/mcp" } } }
```

Les outils, tous en lecture seule, reprennent l'API REST :

| Outil | Rôle |
|---|---|
| `corpus_info` | fonds chargés : source, date du corpus, disponibilité de la recherche |
| `get_document(fonds, document_id)` | résumé commun d'un document de n'importe quel fonds |
| `get_article_at(cid, num, date)` | article en vigueur à une date (défaut : aujourd'hui) |
| `get_article(article_id)` | version d'article par identifiant LEGIARTI… |
| `get_article_history(cid, num)` | toutes les versions d'un article |
| `list_codes` | tous les codes, triés par titre |
| `get_text(cid, date)` | version d'un texte en vigueur à une date |
| `get_toc(cid, parent, date)` | sommaire à une date, niveau par niveau |
| `get_section(section_id, date)` | section à une date, avec ses sections parentes |
| `get_links(object_id)` | liens d'un article ou d'un texte |
| `search_articles(query, cid, state, date, nature, validity, date_from, date_to, sort, …)` | recherche plein texte dans les articles (par défaut : en vigueur) |
| `search_texts(query, nature, state, date, validity, date_from, date_to, sort, …)` | recherche dans les titres des textes |
| `get_jorf_text(text_id)` | texte publié au JO, avec sa version consolidée LEGI |
| `get_jorf_toc(text_id)`, `get_jorf_text_articles(text_id, section_id, limit, offset)` | sommaire complet ; articles avec leur texte |
| `get_jorf_article(article_id)`, `get_jorf_links(text_id)` | article JORFARTI… ; liens d'un texte |
| `find_jorf_texts(nor, num, nature, date, limit, offset)` | textes par NOR, numéro, nature ou date de publication |
| `get_journal(journal_id, date)` | numéro(s) du JO avec leur sommaire (défaut : le plus récent) |
| `search_jorf_texts(query, nature, date_from, date_to, sort, …)`, `search_jorf_articles(query, text_id, nature, …)` | recherche plein texte dans le JORF |
| `get_decision(fonds, decision_id)` | décision par identifiant (CONSTEXT…), avec son texte |
| `find_decisions(fonds, number, nature)` | décisions portant un numéro (il peut y en avoir plusieurs) |
| `search_decisions(fonds, query, nature, date_from, date_to, court, formation, sort, …)` | recherche plein texte dans les décisions |
| `list_decision_filters(fonds)` | valeurs acceptées par les filtres `nature`, `court` et `formation` |

Chaque résultat est une enveloppe `{fonds, source, corpus_date, data}` (`corpus_info` : une entrée par fonds). Les erreurs (introuvable, paramètre invalide,
recherche indisponible) sont des résultats d'outil en erreur dont le message cite aussi la source.
Sur `127.0.0.1`, les en-têtes `Host` et `Origin` sont vérifiés (protection contre le *DNS rebinding*).
Sur une autre adresse (`--host 0.0.0.0` dans Docker), le contrôle d'accès relève du réseau.

## Contribuer

Python ne tourne que dans le conteneur `dev` (Python 3.14, dépendances figées, sans réseau) :

```sh
docker compose build dev                               # après toute modification de requirements*.txt ou du Dockerfile
docker compose run --rm dev ruff check .               # linter
docker compose run --rm dev python -m pytest           # tests, sur les fixtures de tests/fixtures/
scripts/airgap-test.sh                                 # procédure airgap complète, sans réseau
```

Les décisions d'architecture sont dans [docs/adr/](docs/adr/) ; les conventions du dépôt dans [CLAUDE.md](CLAUDE.md).
Code et identifiants en anglais ; interface, documentation et messages de commit en français.

L'intégration continue ([ADR 0011](docs/adr/0011-integration-continue.md)) lance le linter, les tests et la procédure airgap
sur chaque PR. Chaque tag `vX.Y.Z` publie l'image sur GHCR et joint le kit d'installation hors ligne à la release.
Chaque nuit, le dernier delta de chaque fonds DILA est importé sur les fixtures pour détecter un changement de format.

## Licences

- Code : [EUPL-1.2](LICENSE).
- Données : open data de la DILA, [Licence Ouverte 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence/).
  Les archives de `tests/fixtures/` en sont des extraits.
- Police Marianne (`legiclone/web/static/fonts/`) : typographie de la marque de l'État, à usage réservé
  (voir [sa note](legiclone/web/static/fonts/README.md)).
