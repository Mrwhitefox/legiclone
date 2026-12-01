# Décisions d'architecture

Format court : contexte, décision, alternatives écartées, conséquences. Une décision acceptée ne se modifie pas : on la remplace par un nouvel ADR.

| N° | Décision | Statut |
|---|---|---|
| [0001](0001-corpus-hors-git-et-bundle.md) | Corpus hors git et format du bundle | accepté |
| [0002](0002-stockage-sqlite-fts5.md) | Stockage : SQLite et FTS5 | accepté |
| [0003](0003-stack-python.md) | Stack applicative : Python | accepté |
| [0004](0004-reutilisation-legi-py.md) | Réutilisation de legi.py, isolé derrière un module interne | accepté |
| [0005](0005-import-fonds-hors-legi.md) | Import des fonds hors LEGI et modèle commun | accepté, modifié par 0009 |
| [0006](0006-index-apres-import.md) | Index et index plein texte construits après chaque import | accepté |
| [0007](0007-image-et-procedure-airgap.md) | Image de production et procédure airgap | accepté |
| [0008](0008-adressage-par-fonds.md) | Adressage par fonds : URL, enveloppe, découverte des bases | accepté |
| [0009](0009-jorf-textes-publies.md) | JORF : textes publiés, sans état ni vigueur | accepté |
| [0010](0010-interface-web.md) | Interface web : JavaScript local, recherche fédérée, préférences dans le navigateur | accepté |
| [0011](0011-integration-continue.md) | Intégration continue, publication et contrôle nocturne des deltas | accepté |
| [0012](0012-filtres-recherche.md) | Filtres et tri de la recherche plein texte | accepté |
