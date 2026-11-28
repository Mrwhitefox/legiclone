# Vision

## En une phrase

LegiClone est un miroir **hors ligne, fidèle et traçable** des fonds open data de la DILA. Il permet de consulter le droit français consolidé et la jurisprudence sans accès à Internet, aussi bien pour des humains que pour des IA.

## Public visé

### Juristes en milieu isolé
Avocats, juristes d'entreprise ou d'administration qui travaillent sur des postes ou des réseaux sans accès à Internet (défense, santé, industrie sensible…).
- **Contraintes** : aucun réseau. Ils ont besoin d'un texte exact et d'une référence citable (identifiant DILA, état, dates de vigueur, date du corpus).
- **Interface** : web.

### Équipes IA / LLM locaux
Développeurs qui connectent un modèle local au droit, sans sortie réseau.
- **Contraintes** : des réponses structurées et stables, du texte nettoyé du HTML, et une traçabilité suffisante pour que le modèle cite ses sources.
- **Interfaces** : API REST et serveur MCP.

L'administrateur système qui installe le miroir et le met à jour joue un **rôle de soutien**. La procédure airgap (Docker, import des archives DILA) doit lui rester simple, sans pour autant faire de lui un public visé.

## Cas d'usage

1. **Lire un article à une date** : obtenir la version en vigueur à une date donnée.
   *Exemple :* article 1240 du Code civil au 2020-01-01, qui renvoie `LEGIARTI000032041571` avec son état et ses dates de vigueur.
2. **Rechercher en plein texte** : trouver les articles, textes ou décisions qui contiennent des mots, avec des filtres par fonds, texte, nature, état et date.
3. **Retracer l'historique et parcourir le sommaire** : lister toutes les versions d'un article et naviguer dans l'arborescence d'un code telle qu'elle était à une date donnée.
4. **Suivre les liens entre textes** : voir ce qu'un article cite, ce qui le crée, le modifie ou l'abroge, et ce qui le cite.

Ces quatre cas sont accessibles de la même façon par le web (humains) et par l'API ou MCP (IA).

## Périmètre de la première version

| Domaine | Contenu de la v1 |
|---|---|
| **Fonds** | LEGI (droit consolidé), JORF (Journal officiel), CASS (Cour de cassation), JADE (juridictions administratives), CONSTIT (Conseil constitutionnel) |
| **Fonctions** | les quatre cas d'usage ci-dessus. Pour la jurisprudence : recherche et lecture par identifiant |
| **Interfaces** | page web minimale sans ressource distante, API REST, serveur MCP en HTTP |
| **Livraison** | images Docker, procédure airgap (`sync` côté connecté, `import` côté airgappé, `docker save` / `docker load`) |

**Exigences transverses** (voir `CLAUDE.md`) :
- toute réponse indique la source DILA et la date du corpus ;
- tout résultat porte son identifiant DILA, son état et ses dates de vigueur, sans jamais afficher la date sentinelle `2999-01-01`.

## Hors périmètre

| Élément | Statut |
|---|---|
| Comptes, authentification, droits, annotations | **Exclu définitivement** : l'outil fonctionne en lecture seule et la sécurité relève du réseau |
| Interprétation, résumé ou génération par une IA intégrée | **Exclu définitivement** : LegiClone fournit le texte sans le commenter. Le raisonnement revient à l'IA cliente |
| Recherche sémantique (embeddings, modèle local) | Reporté après la v1 |
| KALI (conventions collectives) et autres fonds | Reporté après la v1 |

## Principes

- **Aucun appel réseau à l'exécution** : pas de CDN, de police distante, de télémétrie ni de téléchargement.
- **Corpus hors git** : le code et les données évoluent séparément.
- **Lecture seule** : LegiClone ne modifie jamais le corpus.
- **Fidélité** : le texte reproduit celui de la DILA. Le nettoyage HTML sert l'affichage et la transmission aux IA, et ne doit jamais altérer le contenu juridique.

## Risques et questions ouvertes

- **Import des fonds hors LEGI** : legi.py ne prend en charge que LEGI. JORF, CASS, JADE et CONSTIT demandent un import propre à chaque fonds, à décider dans un ADR.
- **Jurisprudence sans vigueur datée** : la logique « à une date » ne s'applique pas aux décisions de justice. Il faut prévoir un modèle commun aux fonds et des parties propres à chacun.
- **Modèle de données** : `docs/data-model.md` ne décrit que LEGI. Il faudra le compléter fonds par fonds.
- **Volume** : le volume du corpus et la durée d'import seront nettement plus importants qu'avec LEGI seul, ce qui pèsera sur le bundle airgap, l'index plein texte et la CI nocturne.
- **Charge de la v1** : avec cinq fonds, la v1 est plus ambitieuse que prévu. **Décision** : la v1 est d'abord construite de bout en bout sur LEGI, puis les autres fonds y sont ajoutés avant sa publication (voir `docs/ROADMAP.md`, étapes 2 et 5).
