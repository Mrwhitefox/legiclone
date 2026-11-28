# ADR 0002 — Stockage : SQLite et index plein texte FTS5

- **Statut** : accepté
- **Date** : 2026-11-28

## Contexte
legi.py produit déjà une base SQLite (`docs/data-model.md`). L'application consulte le corpus en **lecture seule**, et un seul processus d'import écrit, hors des heures de consultation. Le déploiement airgappé doit rester simple : le moins de services possible, aucun service réseau externe. La recherche plein texte est dans le périmètre de la v1, mais aucun index FTS n'existe aujourd'hui.

## Décision
- Le stockage repose sur **SQLite**, avec **un fichier par fonds** (`legi.sqlite`, `jorf.sqlite`, …, voir ADR 0005).
- La recherche plein texte utilise **FTS5**, disponible dans le module `sqlite3` de Python (SQLite 3.46 dans l'image `python:3.14-slim`), avec le tokenizer `unicode61 remove_diacritics 2` pour une recherche insensible aux accents.
- L'application ouvre toujours les bases en lecture seule (`file:…?mode=ro`). Seule la commande `import` écrit.
- Le détail des index et de leur reconstruction relève de l'ADR 0006.

## Alternatives écartées
- **PostgreSQL** (+ `tsvector`) : un service de plus à installer, à sauvegarder et à mettre à jour sur le site airgappé, et une migration à faire depuis la sortie de legi.py.
- **Elasticsearch / OpenSearch** : lourds (JVM, mémoire), un service de plus, et une puissance surdimensionnée pour un usage en lecture seule.
- **Moteur embarqué séparé (Tantivy, Xapian, Whoosh)** : il ajoute une dépendance et un second format de données, alors que FTS5 est déjà inclus dans SQLite.

## Conséquences
- Pas de serveur de base de données : le conteneur applicatif suffit, et une sauvegarde se résume à copier des fichiers.
- Les accès concurrents en lecture sont nombreux et sans contrainte. L'écriture n'a lieu qu'à l'import (voir le basculement atomique dans l'ADR 0006).
- La qualité de la recherche dépend de FTS5 : pas de racinisation française native, classement BM25. Cette limite est acceptée en v1, et la recherche sémantique viendra plus tard.
