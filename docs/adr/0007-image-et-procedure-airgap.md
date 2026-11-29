# ADR 0007 — Image de production et procédure airgap

- **Statut** : accepté
- **Date** : 2026-11-28

## Contexte
L'étape 4 (`docs/ROADMAP.md`) rend LegiClone installable sur un réseau isolé. L'ADR 0001 fixe le format du bundle (archives DILA, `SHA256SUMS` signé par `ssh-keygen -Y`).
Il reste à décider :
- l'image livrée et sa construction ;
- l'organisation des commandes `sync` et `import` ;
- la portée de chaque bundle ;
- l'exécution sans réseau.

Deux contraintes viennent de legi.py :
- `tar2sqlite` exige une archive globale dans le répertoire qu'on lui donne ;
- il saute les archives déjà appliquées (`db_meta.last_update`) et reconstruit la base si une globale plus récente apparaît.

## Décision
- **Bundle toujours complet** : la dernière archive globale LEGI et tous les deltas qui la suivent.
  Le répertoire `legi/` du bundle, une fois vérifié, est passé **tel quel** à legi.py, sans copie.
  Réimporter un bundle est sans effet. Un bundle plus récent n'applique que les nouveaux deltas.
- **Signature** :
  - namespace `legiclone-bundle`, identité de signataire `legiclone` ;
  - la clé publique est livrée dans `keys/allowed_signers`, à l'installation ;
  - `SHA256SUMS` couvre tous les fichiers sauf lui-même et sa signature ;
  - l'import refuse tout fichier en trop ou manquant, tout chemin absolu ou contenant `..`, tout lien symbolique, et un `MANIFEST.json` incohérent.
- **Import depuis un répertoire** : une archive `.tar` du bundle est d'abord extraite par l'administrateur, avec `tar`. LegiClone ne lit pas d'archive non vérifiée.
- **Commandes** (`python -m legiclone`) :
  - `sync [--no-download] --key …` : téléchargement via `legi.download`, appelé depuis `legiclone.importers.legi` (ADR 0004), puis bundle signé ;
  - `import bundle <rép.> --allowed-signers …` : vérification, puis import LEGI (ADR 0006) ;
  - `import legi` reste l'import de développement, sans vérification.
- **Image multi-étapes** (un seul `Dockerfile`) :
  - `base` : bibliothèques d'exécution ;
  - `build` : compilateur et venv figé par `requirements.txt` ;
  - `dev` : `build` plus les outils de test, avec le dépôt monté ;
  - `prod` : `base`, venv et code copié. Pas de compilateur, utilisateur non-root (UID 1000), données dans `/data` (`LEGICLONE_DATA_DIR`), *healthcheck* en Python.
- **`ssh-keygen` et UID arbitraire** : `ssh-keygen` refuse de démarrer si l'UID courant n'a pas d'entrée utilisateur.
  C'est le cas avec `user: UID:GID` dans compose. LegiClone lui fournit alors un utilisateur temporaire via `nss_wrapper` (`libnss-wrapper`).
- **compose** : services `dev`, `app` (données en lecture seule), `import` (profil `airgap`, `network_mode: none`) et `sync` (profil `connected`, **seul service avec réseau**).
- **Transport du code** : `scripts/airgap-export.sh` produit un kit (`docker save`, `compose.yaml`, `INSTALL.md`, `SHA256SUMS`).
  **Contrôle** : `scripts/airgap-test.sh` enchaîne bundle, refus d'un bundle altéré, import et service, entièrement sans réseau.

## Alternatives écartées
- **Bundles incrémentaux** (deltas seuls, chaînés au bundle précédent) : beaucoup plus légers, mais avec un second format, une vérification de continuité et davantage de cas à tester. Ils pourront venir plus tard dans un nouvel ADR, si le volume transféré pose problème.
- **Copier les archives vérifiées dans `data/tarballs/`** côté airgappé : copie et espace disque inutiles, puisque le bundle est complet.
- **Image unique (dev = prod)** : elle embarquerait gcc et pytest en production, et le code devrait être monté.
- **Utilisateur créé par un script d'entrée** ou `/etc/passwd` modifiable : solution plus intrusive que `nss_wrapper`, limité à l'appel de `ssh-keygen`.
- **Réseau compose `internal: true`** pour le service `app` : il empêche la publication du port. L'absence de réseau est garantie par l'hôte airgappé, et vérifiée par `airgap-test.sh`.

## Conséquences
- Chaque mise à jour transfère l'archive globale complète.
- L'import se fait service arrêté (`docker compose stop app`), puis le service est redémarré : le noyau lit la date du corpus à l'ouverture.
- La version de LegiClone est définie dans `pyproject.toml` et `legiclone.__version__` (un test vérifie leur égalité). Elle donne aussi le tag de l'image.
- Les autres fonds (étape 5) ajoutent leur répertoire au bundle (`jorf/`, `cass/`…) et leur entrée dans `MANIFEST.json`.
  Fait pour CONSTIT (2026-11-29) : registre `FONDS_SPECS` de `legiclone.bundle`, `sync --fonds`,
  `import bundle --data-dir` (une base par fonds, ADR 0008). Le format du bundle reste `1` : un bundle LEGI seul reste valide.
  Fait pour CASS (2026-11-29) : entrée `cass` de `FONDS_SPECS`, `download_cass`.
  Fait pour JADE (2026-11-29) : entrée `jade` de `FONDS_SPECS`, `download_jade`.
  Fait pour JORF (2026-11-29) : entrée `jorf` de `FONDS_SPECS`, `download_jorf`.
