# ADR 0003 — Stack applicative : Python

- **Statut** : accepté
- **Date** : 2026-11-28

## Contexte
L'import LEGI repose sur legi.py, écrit en Python (ADR 0004). Il faut servir trois interfaces au-dessus d'un même noyau : web, API REST et MCP en HTTP. Tout doit fonctionner sans réseau, ce qui exclut les CDN, les polices distantes et la documentation d'API chargée depuis Internet.

## Décision
- **Langage** : Python 3.14, version figée par l'image Docker.
- **Développement en conteneur** : Python ne tourne jamais sur l'hôte. Le service `dev` de `compose.yaml` monte le dépôt en volume sur `/app`, sans réseau (`network_mode: none`). Les dépendances sont figées dans `requirements.txt` et installées dans l'image. La même base d'image servira à la production (étape 4).
- **Organisation** : un paquet `legiclone` avec un **noyau** sans dépendance web (requêtes « à une date », historique, sommaire, liens, recherche). Les interfaces sont des adaptateurs fins au-dessus de ce noyau.
- **API REST** : FastAPI (validation, schéma OpenAPI). Les pages de documentation (Swagger UI / ReDoc) sont **servies depuis des fichiers locaux** ou désactivées, jamais chargées depuis un CDN.
- **Web** : rendu côté serveur avec Jinja2, CSS et JavaScript éventuels embarqués dans le paquet, sans framework front-end.
- **MCP** : le SDK Python officiel (`mcp`), en transport HTTP, monté dans le même processus que l'API.
- **Serveur** : uvicorn. **Tests** : pytest, sur `tests/fixtures/`.
- **HTML DILA** : il est assaini avant l'affichage web et converti en texte brut structuré avant d'être transmis à une IA, sans altérer le contenu juridique (`docs/VISION.md`).

## Alternatives écartées
- **Go ou Rust** (binaire unique) : il faudrait réécrire l'import ou faire cohabiter deux langages, pour un gain de performance inutile sur une base SQLite locale.
- **Node.js / TypeScript** : même problème de cohabitation avec legi.py.
- **Flask ou Django** : Flask n'offre ni validation ni OpenAPI natives. Django est surdimensionné, et son ORM n'apporte rien sur un schéma imposé par legi.py.
- **Front-end SPA** (React, Vue…) : une chaîne de build et du JavaScript en plus, pour un besoin de consultation simple.

## Conséquences
- Un seul langage, une seule image Docker et un seul processus pour les trois interfaces.
- Les dépendances Python sont figées (fichier de verrouillage) et embarquées dans l'image. Rien n'est téléchargé à l'exécution.
- Un test vérifiera qu'aucune page ni aucun gabarit ne référence une ressource distante (`http://`, `https://` hors liens de citation vers Légifrance).
