# ADR 0001 — Corpus hors git et format du bundle

- **Statut** : accepté
- **Date** : 2026-11-28

## Contexte
Le corpus DILA pèse plusieurs Go, change chaque jour et n'a rien à faire dans l'historique du code (`CLAUDE.md`). Il doit cependant être transporté jusqu'à un site airgappé. Là-bas, rien ne permet de vérifier en ligne qu'il provient bien de la DILA et qu'il est arrivé intact. La v1 couvre cinq fonds : LEGI, JORF, CASS, JADE et CONSTIT (`docs/VISION.md`).

## Décision
- Le corpus n'est **jamais versionné** : `data/` et `*.sqlite` sont ignorés par git. Les tests utilisent uniquement `tests/fixtures/`.
- Le **bundle** transporté est un répertoire (ou une archive `.tar` de ce répertoire) qui contient les **archives DILA telles quelles**, non modifiées :

  ```
  legiclone-bundle-AAAAMMJJ/
    MANIFEST.json      # fonds, archive globale, deltas, date du corpus par fonds, version de LegiClone
    SHA256SUMS         # empreinte SHA-256 de chaque fichier du bundle
    SHA256SUMS.sig     # signature détachée de SHA256SUMS
    legi/   Freemium_legi_global_*.tar.gz, LEGI_*.tar.gz
    jorf/   …
    cass/   …   jade/   …   constit/   …
  ```
- La signature utilise `ssh-keygen -Y sign` / `-Y verify` (OpenSSH, présent partout, sans dépendance supplémentaire). La clé publique de vérification est fournie avec l'installation, pas avec le bundle.
- `import` (côté airgappé) **refuse** un bundle dont la signature ou une empreinte est invalide.
- Les bases SQLite et les index sont **reconstruits sur place** à partir des archives (voir ADR 0006).

## Alternatives écartées
- **Versionner le corpus (git LFS, sous-module)** : volume ingérable, et cela mélange l'historique du code et celui des données.
- **Transporter directement `legi.sqlite`** : l'import sur place serait plus rapide, mais un fichier dérivé ne se compare pas aux archives publiées par la DILA. Il dépend aussi de la version de legi.py et de notre schéma d'index.
- **Signature GPG / minisign** : outils absents de nombreux postes durcis, ou dépendance à ajouter.
- **Empreintes sans signature** : elles détectent une corruption, pas une substitution.

## Conséquences
- L'import complet a lieu côté airgappé et peut durer longtemps, en particulier pour JORF. Il faudra le mesurer à l'étape 4.
- La date du corpus affichée provient du dernier delta de chaque fonds (`MANIFEST.json`, puis `db_meta.last_update` pour LEGI).
- La gestion de la clé de signature (création, rotation, révocation) sera à documenter dans la procédure d'installation.
- Le bundle est vérifiable de bout en bout et réimportable à l'identique.
