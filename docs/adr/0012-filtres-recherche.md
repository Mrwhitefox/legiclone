# ADR 0012 — Filtres et tri de la recherche plein texte

- **Statut** : accepté
- **Date** : 2026-12-01
- **Précise** : ADR 0010 (recherche fédérée)

## Contexte
La recherche plein texte ne savait filtrer que par nature, état et date de vigueur (LEGI), et classait toujours par pertinence.
Pour un juriste, « les textes abrogés », « les décisions de 2020 à 2022 », « la formation plénière » ou « le plus récent d'abord »
sont des besoins courants, à la fois pour l'humain (web) et pour l'IA (API, MCP).

## Décision
- **Vigueur (LEGI)** : `validity` vaut `in_force` (versions en vigueur à la date `at`, défaut aujourd'hui), `repealed` ou `all`.
  `repealed` = versions terminées avant `at` dont l'état est abrogé, périmé, annulé, transféré, disjoint ou substitué
  (`ENDED_STATES`) : le texte ou l'article n'est plus en vigueur. Les anciennes versions simplement `MODIFIE` sont exclues :
  un article modifié vit toujours, dans sa version suivante. `all` renvoie toutes les versions.
  Dans les stores, `validity=None` garde l'ancien comportement (`in_force` si `at`, sinon `all`).
- **Défaut `in_force` dans l'API et le MCP** quand ni `date` (`at`) ni `state` n'est fourni. C'est un **changement de comportement** :
  une recherche sans paramètre ne renvoie plus les anciennes versions ; `validity=all` rétablit l'ancien résultat.
  Avec `date` ou `state`, le comportement est inchangé. Le site web applique le même défaut (« en vigueur »).
- **Filtres par fonds** :
  - LEGI : `nature` (articles ; textes l'avaient déjà), `validity`, `date_from`, `date_to`, `sort` ;
  - JORF : `date_from`, `date_to`, `sort` (en plus de `nature`, `cid`) ;
  - CASS, JADE, CONSTIT : `date_from`, `date_to`, `sort`, et pour CASS et JADE `court` (juridiction) et `formation`.
    Les valeurs possibles sont données par `facets()`, exposées par `GET /api/<fonds>/filters` et l'outil MCP `list_decision_filters` ; CONSTIT n'a ni juridiction ni formation : les passer lève une `ValueError`.
- **Date de la période et du tri** selon le fonds : date d'entrée en vigueur de la version pour les articles LEGI, `date_texte`
  pour les textes LEGI, date de publication pour JORF, date de la décision pour CASS, JADE et CONSTIT.
  Bornes incluses, format `AAAA-MM-JJ`. Les dates inconnues (JADE ancien) sont classées en dernier.
- **Tri** : `relevance` (défaut), `date_desc`, `date_asc` ; à date égale, la pertinence départage.
- **Index FTS LEGI en version 2** : `articles_fts` gagne la colonne `nature`, `textes_fts` la colonne `date_texte` (colonnes `UNINDEXED` :
  elles filtrent sans changer le classement). Un index v1 est refusé (« version inattendue : relancer l'import ») ;
  **le plein texte LEGI doit être réimporté** (`import legi`) ; les autres fonds n'ont pas changé.
- **Erreurs** : une valeur inconnue (`validity`, `sort`) ou une date invalide lève `ValueError` dans les stores ; l'API répond 422 (enveloppe
  d'erreur habituelle), le MCP renvoie une erreur d'outil, le web affiche le message sur la page de recherche (400 pour un fragment).
- **Noms** : paramètres d'URL du web en français (`vigueur=abroge|toutes`, `date`, `nature`, `code`, `du`, `au`, `tri=recent|ancien`,
  `juridiction`, `formation`), comme `date` l'était déjà ; paramètres de l'API et du MCP en anglais (`validity`, `date_from`, `date_to`,
  `sort`, `court`, `formation`), comme le reste du code. Dans la vue « Tout » et les liens d'onglet, seuls les filtres communs
  (vigueur, date, du, au) sont conservés ; `nature`, `code`, `tri` et les filtres de décisions sont propres à un onglet.
- Une page de texte LEGI propose « Rechercher dans ce texte » : recherche d'articles avec `code=<LEGITEXT…>` à la date de la page.

## Alternatives écartées
- **Facettes avec compteurs** (nombre de résultats par nature, juridiction, année) : un `GROUP BY` sur toutes les correspondances FTS5
  coûte autant qu'un comptage exact, que l'ADR 0010 plafonne justement. Les listes de valeurs (`natures()`, `facets()`) sont calculées
  une fois, sans compteur de recherche.
- **Tri par nature** : peu utile, la nature se filtre déjà.
- **Conserver l'ancien défaut de l'API** (toutes les versions) : surprend l'IA, qui cite alors un article abrogé comme s'il s'appliquait.
- **Filtrer sur les tables principales après la recherche** : casse la pagination et le plafond du comptage ; les colonnes `UNINDEXED` de
  l'index filtrent dans la même requête.

## Conséquences
- Le tri par date examine **toutes** les correspondances avant de couper à la page (FTS5 ne trie que par `rank` à moindre coût) :
  un terme très fréquent sans autre filtre coûte plus qu'un classement par pertinence. Les filtres (nature, période, vigueur) bornent ce coût.
- Après mise à jour, sans réimport LEGI, la recherche LEGI est indisponible (503 / erreur d'outil) mais la consultation reste possible.
- Tests : stores, API, MCP et web couvrent chaque filtre ; `docs/INSTALL.md` et le bundle airgap passent par `import`, donc recréent l'index.
