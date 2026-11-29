# ADR 0010 — Interface web : JavaScript local, recherche fédérée, préférences dans le navigateur

- **Statut** : accepté
- **Date** : 2026-11-29
- **Précise** : ADR 0003 (« JavaScript éventuel embarqué »)

## Contexte
L'accueil empile une liste technique des fonds, une recherche à sept boutons radio, un bloc par fonds et une longue liste de codes.
Le site doit devenir un outil du quotidien : peu de clics, une seule barre de recherche, des favoris, un historique.
Certaines de ces fonctions demandent du JavaScript, que la CSP actuelle (`default-src 'none'`, sans `script-src`) bloque.
Le miroir reste airgappé et sans compte utilisateur : aucune donnée personnelle ne doit être conservée côté serveur.

## Décision
- **JavaScript local, en amélioration progressive** : un seul fichier `legiclone/web/static/app.js`, sans dépendance ni chaîne de build,
  servi par l'application. Toute page reste utilisable sans JavaScript (formulaires, liens de pagination, champ date dans `<details>`).
- **CSP élargie** au strict nécessaire : `script-src 'self'; connect-src 'self'`. Pas de script en ligne, pas d'`eval`, aucune origine externe.
- **Recherche fédérée** : une barre unique cherche dans tous les fonds chargés. La réponse s'ouvre sur une vue « Tout »
  (les meilleurs résultats de chaque fonds), puis un onglet par fonds. Les compteurs sont plafonnés : au-delà de 1 000, « 1 000+ »
  (`search_count(…, cap=1000)` compte au plus `cap + 1` lignes, pour borner le coût d'une requête FTS5 fréquente).
- **Résolution d'identifiants** (`legiclone/resolve.py`) : si le texte saisi est un identifiant reconnu et présent dans un fonds chargé
  (`LEGIARTI…`, `JORFTEXT…`, `JURITEXT…`, NOR, ECLI, n° de pourvoi, de requête, « 2010-1 QPC »…), la barre ouvre directement le document.
  Règle prudente : un mot ou un nombre nu n'est jamais pris pour un identifiant, et un numéro de décision n'est résolu
  que s'il désigne exactement une décision, tous fonds confondus. Sinon, c'est une recherche plein texte ordinaire.
- **Défilement infini par fragments HTML** : une liste de résultats porte `data-next` ; l'URL avec `fragment=1` renvoie les seuls `<li>`
  et l'en-tête `X-Next` (absent sur la dernière page). Sans JavaScript, les liens « suivant » restent la voie normale.
- **Préférences et historique dans le navigateur seulement** : codes épinglés et dernières recherches ou consultations sont stockés
  dans `localStorage` (`lc.pins`, `lc.history`). Rien n'est envoyé ni conservé côté serveur ; aucun cookie.

## Alternatives écartées
- **Pas de JavaScript du tout** : ni raccourci clavier, ni favoris personnels, ni défilement infini, sauf à stocker des préférences côté serveur.
- **Framework front-end** (React, htmx…) : une dépendance et une chaîne de build pour quelques comportements simples (ADR 0003).
- **Préférences côté serveur** (cookie, base) : des données personnelles à protéger et à sauvegarder, pour un miroir sans compte.
- **Compter tous les résultats** : `count(*)` sur un terme fréquent parcourt tout l'index, à chaque frappe ; le plafond suffit à l'usage.
- **Recherche par fonds seulement** : l'utilisateur doit savoir à l'avance où se trouve la réponse.

## Conséquences
- Les tests vérifient la CSP (`script-src 'self'`), l'absence de ressource distante et le fonctionnement sans JavaScript (rendu serveur).
- Les stores exposent `search_count`, `document_count` et `latest` ; le web, l'API et le MCP peuvent les réutiliser.
- Un historique ou des épingles ne suivent pas l'utilisateur d'un navigateur à l'autre : c'est le prix de l'absence de stockage serveur.
- La règle de détection des identifiants est documentée dans `legiclone/resolve.py` ; l'élargir (autre format de numéro) se fait là.
