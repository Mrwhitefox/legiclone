# Leçons des fonds précédents

À lire au début de chaque étape, pour la sous-section du fonds le plus proche
(décisions : CONSTIT puis CASS ; textes versionnés : LEGI).

## CONSTIT (5.2, 2026-11-29)
- **Accès à `data/`** : l'agent ne peut ni lire ni explorer `data/`, même via le conteneur (refusé par le classifieur).
  Seul `ls data/tarballs` est autorisé. C'est donc l'utilisateur qui lance le script de fixture et colle la sortie.
- **Choisir l'échantillon sans voir les données** : le script de fixture a un mode `--stats` (décompte par nature,
  avec exemples d'identifiants), que l'utilisateur lance d'abord. L'échantillon se désigne par numéro + nature
  ou par identifiant DILA, et doit couvrir les cas tordus que `--stats` révèle.
- **Archives** : nom de l'archive globale `Freemium_<fonds>_global_AAAAMMJJ-HHMMSS.tar.gz`, deltas `<FONDS>_AAAAMMJJ-HHMMSS.tar.gz`.
  Le delta reprend l'arborescence du global sous un dossier daté, sans dossier `delta/`. Un delta fait quelques dizaines de Ko :
  on le copie en entier dans les fixtures. Le format des suppressions (`liste_suppression_*.dat`) n'a pas été observé
  sur CONSTIT. Il est supposé identique à LEGI et testé avec un delta synthétique fabriqué dans le test.
- **Identifiant** : seul l'identifiant DILA est unique. Le numéro d'une décision ne l'est pas, même avec la nature
  (`61-1` AUTR/AR16, `2022-5813 AN /` publié deux fois). Les numéros composés (`et autres`, `R`, `1230/1231`) se stockent tels quels.
- **XML** : champs vides fréquents (→ `NULL`), valeurs bouche-trous (`2999-01-01`, `SUPPRIME`), titres avec espaces finaux.
  Le corps ne contient que des `<br/>` : `legiclone.text.html_to_text` suffit. Pas de lien vers LEGI ou JORF.
- **Importeur** : schéma propre au fonds, table `archives` pour l'idempotence, reconstruction dans un `.tmp` puis `rename`.
  Le plein texte n'est reconstruit que s'il est périmé, pour que la base reste identique à l'octet près si rien ne change.
- **Branchement des décisions, réutilisable pour CASS et JADE** :
  - modèles `Decision` et `DecisionHit` ;
  - attribut `kind = "decisions"` sur le store ;
  - `decisions_router` dans l'API ;
  - outils MCP `get_decision`, `find_decisions` et `search_decisions`, avec un paramètre `fonds` ;
  - pages `/<fonds>/decisions…`, et le fonds proposé dans la recherche commune.

  Un nouveau fonds de décisions n'a qu'à fournir un store qui hérite de `DecisionStore` (voir CASS).
- **Pièges de test** : les pages web ne doivent contenir aucune URL externe (le test `REMOTE`), donc `URL_CC` est absente du web.
  Vérifier les hypothèses sur le contenu (« aucune QPC ne parle d'association ») avant de les écrire dans un test.
- **Procédure airgap** (faite après coup, maintenant étape 7) : le nom du bundle suit le delta le plus récent de tous
  les fonds ; une archive CONSTIT est petite, mais le bundle reste complet (une globale par fonds).

## CASS (5.3, 2026-11-29)
- **Fixture d'un gros fonds** : globale de 145 000 XML, deltas de plusieurs Mo. `make_cass_fixture.py` réduit
  les deltas de plus de 2 Mo à un échantillon, au lieu de les copier en entier comme pour CONSTIT.
  Garder un global et un delta sans décision commune : 21 + 23 décisions suffisent.
- **Champs obligatoires** : seuls `ID` et `DATE_DEC` sont toujours présents. Le contrôle de CONSTIT (nature et numéro
  obligatoires) rejetterait des décisions. Vérifier avec `--stats` ce qui est vraiment toujours rempli avant de l'exiger.
- **Fonds hétérogène** : CASS contient aussi le Tribunal des conflits (`JURIDICTION`, sans formation).
  Des balises sont toujours vides (SIEGE_APPEL, DEMANDEUR…) : ne pas les stocker. `ANCIEN_ID` est inutilisable.
- **Numéro d'affaire (pourvoi)** : absent, multiple (jusqu'à 59) ou partagé par plusieurs décisions.
  D'où une table annexe `affaires`, et une forme stockée normalisée (`07-21881`) alors que le titre l'écrit pointé (`07-21.881`).
  La recherche par numéro essaie, dans l'ordre : ECLI, pourvoi normalisé, numéro de registre.
- **HTML ancien** : entités numériques cp1252 (`&#133;`, `&#147;`…) qui donnent U+0080–U+009F → `legiclone.text.fix_cp1252`
  sur tous les champs texte. `&lt;br/&gt;` échappé deux fois dans `CITATION_JP` : rétabli à l'import. À tester sur JADE.
- **Liens** : `CITATION` est du texte libre sans identifiant (rien à résoudre). La cible d'une `SUITE_PROCEDURALE`
  peut être hors du fonds (décision de cour d'appel) : l'afficher sans lien.
- **Branchement** : `Decision` généralisé (nature et numéro optionnels, champs propres au fonds avec valeur par défaut,
  `RelatedDecision`) et base commune `DecisionStore` (`store/decisions.py`) pour CONSTIT et CASS.
  Un nouveau fonds de décisions hérite de `DecisionStore` et n'ajoute que ses champs.
- **Pièges de test** : des noms de tables communs avec LEGI (`sommaires`, `liens`) font échouer `test_legi_schema_confined` :
  y autoriser les fichiers du fonds. Dans `test_bundle.py`, le nom du bundle et les dates changent avec chaque fonds
  (ici `legiclone-bundle-20261125`). Le numéro de ligne de `SHA256SUMS` est maintenant dérivé de `BUNDLE_FILES`.
