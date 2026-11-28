# LegiClone — miroir hors ligne de Légifrance

Miroir local des fonds open data de la DILA (LEGI d'abord), déployable en environnement airgappé via Docker.
Deux interfaces : web (humains), API REST + serveur MCP (IA). Feuille de route : `docs/ROADMAP.md`.

## Principes non négociables
- Aucun appel réseau à l'exécution : pas de CDN, de polices distantes, de télémétrie ni de téléchargement au démarrage.
- Le corpus n'est jamais dans git. Code et données évoluent séparément.
- Toute réponse (web, API, MCP) indique la source DILA et la date du corpus.
- Tout résultat porte l'identifiant DILA (`LEGIARTI…`, `LEGITEXT…`), l'état et les dates de vigueur.

## Règles de travail
- Ne jamais lire `data/` (archives DILA + `legi.sqlite`, plusieurs Go) : utiliser `tests/fixtures/`.
  Pour explorer la base, passer par des requêtes SQL ciblées (`LIMIT`), jamais par une lecture du fichier.
- Décisions d'architecture : `docs/adr/`. Proposer une nouvelle décision plutôt que s'en écarter.
- Lancer les tests avant de déclarer une tâche terminée.
- Code et identifiants en anglais ; interface, documentation et messages de commit en français.

## Environnement
- Python dans `venv/` (legi.py installé : `venv/bin/python -m legi.tar2sqlite data/legi.sqlite data/tarballs`).
- Pas de `sqlite3` en ligne de commande : utiliser le module Python `sqlite3`.
- Ne jamais lancer de commande avec `sudo`.

## Commandes
- Tests : (à compléter)
