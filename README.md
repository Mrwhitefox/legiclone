# LegiClone

Miroir hors ligne des fonds open data de Légifrance (DILA), conçu pour être déployé en environnement airgappé avec Docker.

- Une interface web pour consulter les textes.
- Une API REST et un serveur MCP pour les outils d'IA.

Projet en démarrage : voir [docs/ROADMAP.md](docs/ROADMAP.md).

## Données

Les données proviennent de l'open data de la DILA (Licence Ouverte 2.0). Elles ne sont pas stockées dans ce dépôt :
chaque déploiement les télécharge depuis la DILA (côté connecté) puis les transfère dans l'environnement airgappé.

## API REST

`python -m legiclone serve` (options `--db`, `--fts`, `--host`, `--port`) sert l'API (`/api/legi/…`) et le site web (`/`) sur `http://127.0.0.1:8000`.
Toute réponse est une enveloppe `{"source", "corpus_date", "data"}` (ou `"error"` en cas d'erreur).
Le schéma OpenAPI est servi sur `/api/openapi.json`. Swagger UI et ReDoc sont désactivés, car ils chargent leurs ressources depuis un CDN.

| Route | Usage |
|---|---|
| `GET /api/legi/corpus` | corpus chargé, date, disponibilité de la recherche |
| `GET /api/legi/texts/{cid}/articles/{num}?date=` | article en vigueur à une date (défaut : aujourd'hui) |
| `GET /api/legi/texts/{cid}/articles/{num}/history` | toutes les versions d'un article |
| `GET /api/legi/articles/{LEGIARTI…}` | version d'article par identifiant |
| `GET /api/legi/texts/{cid}?date=` | version d'un texte en vigueur à une date |
| `GET /api/legi/text-versions/{LEGITEXT…}` | version de texte par identifiant |
| `GET /api/legi/texts/{cid}/toc?date=&parent=` | sommaire à une date, niveau par niveau |
| `GET /api/legi/links/{id}` | liens d'un article ou d'un texte (cite, modifie, abroge…) |
| `GET /api/legi/search/articles?q=&cid=&state=&date=&limit=&offset=` | recherche plein texte dans les articles |
| `GET /api/legi/search/texts?q=&nature=&state=&date=&limit=&offset=` | recherche dans les titres des textes |

Codes d'erreur : 404 (introuvable), 422 (paramètre ou date invalide), 503 (index plein texte absent ou périmé).
