# ADR 0009 — JORF : textes publiés, sans état ni vigueur

- **Statut** : accepté
- **Date** : 2026-11-29
- **Modifie** : ADR 0005 (classement de JORF parmi les textes versionnés)

## Contexte
L'ADR 0005 range JORF avec LEGI parmi les « textes versionnés » : état, dates de vigueur, sommaire, articles, liens.
L'exploration du fonds (`docs/fonds/jorf.md`, archive globale du 2026-11-08 et 40 deltas) montre que le JORF ne porte pas ces informations :

- `ETAT` est toujours vide ; `DATE_DEBUT` et `DATE_FIN` valent `2999-01-01` (articles) ou sont vides (textes) dans tout le global ;
- chaque texte n'a qu'une version : celle publiée au Journal officiel, à une date de publication (`DATE_PUBLI`) ;
- l'état et la vigueur relèvent de LEGI. Les objets JORF y renvoient souvent par `VERSIONS/VERSION/LIEN_ART|LIEN_TXT`
  (`LEGIARTI…`, `LEGITEXT…`, avec un `etat` LEGI), mais cet état est un instantané pris à la date de l'export JORF.

Afficher un état ou des dates de vigueur pour un objet JORF reviendrait à inventer une donnée, ce que l'ADR 0005 refuse déjà pour la jurisprudence.

## Décision
- Le modèle commun (`Document`) reçoit une troisième spécialisation, **texte publié**, pour JORF :
  date de publication (date de référence, `DATE_PUBLI`), date de signature (`DATE_TEXTE`), Journal officiel (numéro, date),
  NOR, numéro, nature, ELI, sommaire, articles, liens. **Ni état, ni dates de vigueur, ni lecture « à une date ».**
- **Renvoi vers LEGI** : `jorf.sqlite` conserve la correspondance JORF → LEGI tirée de `VERSIONS` (table `versions_legi`).
  - si `legi.sqlite` est présent, l'état et les dates de vigueur de la version consolidée sont lus **dans LEGI**,
    et la réponse cite la date du corpus LEGI ;
  - sinon, seul l'identifiant LEGI est donné, sans état.
  - l'`etat` relevé dans le XML JORF est stocké tel quel, mais n'est jamais présenté comme l'état actuel.
- Les sentinelles (`2999-01-01`) sont stockées `NULL` et jamais affichées.

## Alternatives écartées
- **Modèle LEGI avec état « inconnu » partout** : des millions de champs vides, et un faux parallèle avec LEGI qui laisse croire
  qu'un état pourrait exister.
- **Afficher l'`etat` LEGI relevé dans le XML JORF** : il date de l'export JORF et peut contredire la base LEGI du même miroir.
- **Ne pas importer la correspondance vers LEGI** : on perdrait le seul chemin fiable vers le droit en vigueur.

## Conséquences
- `CLAUDE.md` est précisé : textes versionnés (LEGI) : état et dates de vigueur ; textes publiés (JORF) : date de publication ;
  décisions : date de la décision.
- Le noyau, l'API, le MCP et le web traitent JORF comme un type à part : pas de paramètre « à une date », pas de colonne d'état.
- L'affichage de l'état LEGI depuis une page JORF crée une dépendance optionnelle entre deux bases ; chaque information garde
  la date du corpus de son propre fonds (ADR 0005, 0008).
- Schéma : `docs/data-model.md`, section JORF.
