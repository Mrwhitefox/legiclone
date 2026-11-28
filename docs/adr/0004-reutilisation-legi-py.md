# ADR 0004 — Réutilisation de legi.py, isolé derrière un module interne

- **Statut** : accepté
- **Date** : 2026-11-28

## Contexte
[legi.py](https://github.com/Legilibre/legi.py) (version 0.6, licence CC0) importe les archives LEGI (globale et deltas) dans SQLite et gère les mises à jour incrémentales. Son schéma a des particularités documentées dans `docs/data-model.md` §4 et §6 : sentinelle `2999-01-01`, `etat` NULL, colonnes internes `_reversed` / `_source`, HTML brut. Le projet est peu actif, et son schéma peut changer (`db_meta.schema_version`).

## Décision
- La v1 **réutilise legi.py** pour l'import LEGI, sans le modifier, dans une version figée.
- L'appel se fait **uniquement** par le module interne `legiclone.importers.legi`, qui lance `python -m legi.tar2sqlite`, puis contrôle le résultat (`db_meta.schema_version == 6`, `last_update`).
- La lecture du schéma legi.py est **confinée** à `legiclone.store.legi`. Ce module transforme les lignes en objets du noyau :
  - la sentinelle `2999-01-01` devient « pas de fin » ;
  - un `etat` NULL est déduit des dates ;
  - le HTML est nettoyé ;
  - les colonnes `_*` sont masquées.
- Le reste du code (noyau, API, MCP, web) n'importe jamais `legi` et ne contient aucun nom de table legi.py.
- Tout schéma inattendu fait **échouer l'import** : on ne sert jamais une base dont le schéma est inconnu.

## Alternatives écartées
- **Écrire notre propre parseur LEGI** : il faudrait réécrire la gestion des deltas et des cas tordus déjà traités par legi.py. Reporté, et rendu possible plus tard par cette isolation.
- **Forker legi.py** : une maintenance à notre charge dès le premier jour, sans besoin avéré.
- **Utiliser le schéma legi.py partout** : couplage fort, et les pièges du schéma (sentinelle, `_reversed`) se diffuseraient dans l'API.

## Conséquences
- Un remplacement futur de legi.py ne touchera que deux modules.
- Les dépendances de legi.py (`hunspell`, `libarchive-c`, `lxml`…) entrent dans l'image Docker. `requests` n'est jamais utilisé à l'exécution, car l'import lit des archives locales.
- La compatibilité de legi.py avec la version de Python de l'image est à vérifier à chaque montée de version (CI nocturne, étape 6).
