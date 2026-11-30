# Installation hors ligne (airgap)

LegiClone s'installe sur un réseau isolé en deux temps. Côté **connecté**, on prépare l'image Docker et un **bundle** signé des archives DILA.
Côté **airgappé**, on charge l'image, on vérifie et on importe le bundle, puis on lance le service.
Le code et le corpus voyagent séparément (ADR 0001, 0007). Seul le service `sync`, côté connecté, accède au réseau.

```
 côté connecté                                   côté airgappé
 ─────────────                                   ─────────────
 scripts/airgap-export.sh ─► kit (image) ──┐
 compose run sync         ─► bundle signé ─┼─► support amovible ─► docker load, import bundle, up app
 clé publique (une fois)  ─────────────────┘
```

## Prérequis

- Docker avec le greffon `docker compose`, des deux côtés.
- Côté connecté : le dépôt LegiClone et un accès HTTPS à `echanges.dila.gouv.fr`.
- Espace disque côté airgappé, mesuré sur le corpus LEGI du 2026-11-23 :
  - `legi.sqlite` : 5,4 Gio ;
  - `legi-fts.sqlite` : 3,3 Gio, plus autant pendant sa reconstruction ;
  - le bundle lui-même (archives DILA).
- Durée d'un import complet de LEGI : environ 20 minutes (17 min mesurées, ADR 0006).

Les conteneurs tournent avec l'UID 1000 par défaut. Pour utiliser ton propre UID, exporte-le avant chaque commande `docker compose` : `export UID; export GID=$(id -g)`.
Les répertoires `data/`, `bundles/` et `keys/` doivent appartenir à cet utilisateur.

## 1. Clé de signature (une seule fois, côté connecté)

Le bundle est signé avec une clé SSH. L'import refuse tout bundle dont la signature ou une empreinte est invalide.

```sh
mkdir -p keys
ssh-keygen -t ed25519 -C legiclone-bundle -f keys/legiclone_sign     # protège-la par une phrase de passe ou un stockage sûr
echo "legiclone $(cat keys/legiclone_sign.pub)" > keys/allowed_signers
```

- `keys/legiclone_sign` (clé privée) **reste côté connecté**. Elle ne doit jamais entrer dans git ni dans un bundle.
- `keys/allowed_signers` (clé publique) est copié **une fois**, à l'installation, côté airgappé. Il ne voyage pas avec les bundles.
  Chaque ligne commence par l'identité `legiclone`.
- Avec une phrase de passe, `sync` la demande : lance-le dans un terminal interactif.

**Rotation** :
1. Crée une nouvelle clé.
2. Ajoute sa ligne à `allowed_signers` côté airgappé : les deux clés sont alors acceptées.
3. Signe les bundles suivants avec la nouvelle clé.
4. Retire l'ancienne ligne.

**Révocation** : supprime la ligne de la clé compromise dans `allowed_signers` côté airgappé. Ses bundles sont refusés dès l'import suivant.

## 2. Kit d'installation (côté connecté, à chaque nouvelle version de LegiClone)

```sh
scripts/airgap-export.sh
```

Le script produit `dist/legiclone-<version>/` :
- `legiclone-image-<version>.tar.gz` (sortie de `docker save`) ;
- `compose.yaml` ;
- ce guide ;
- `SHA256SUMS`.

Le même kit est joint à chaque release GitHub (ADR 0011) : télécharger ses fichiers dans un même répertoire, puis
vérifier `sha256sum -c SHA256SUMS`. L'image est aussi publiée sur GHCR (`ghcr.io/mrwhitefox/legiclone:<version>`) ;
après un `docker pull`, la retaguer `legiclone:<version>`, le nom attendu par `compose.yaml`.

## 3. Bundle du corpus (côté connecté, à chaque mise à jour)

```sh
docker compose --profile connected run --rm sync
```

`sync` télécharge dans `data/tarballs/` les archives LEGI, CONSTIT, CASS, JADE et JORF manquantes, puis crée `data/bundles/legiclone-bundle-AAAAMMJJ/`,
nommé d'après la date du delta le plus récent, tous fonds confondus.
Le bundle est **toujours complet** : pour chaque fonds, la dernière archive globale et tous les deltas qui la suivent.
Pour limiter le bundle à certains fonds, ajoute `--fonds legi` (liste séparée par des virgules ; par défaut, tous les fonds).
Le contenu du bundle :
- `MANIFEST.json` ;
- `SHA256SUMS` ;
- `SHA256SUMS.sig` ;
- un répertoire par fonds (`legi/`, `constit/`, `cass/`, `jade/`, `jorf/`), avec les archives DILA non modifiées.

Pour refaire un bundle sans rien télécharger, ajoute `--no-download --key /keys/legiclone_sign`.

Pour le transport, tu peux regrouper le bundle en un seul fichier :

```sh
tar -C data/bundles -cf legiclone-bundle-AAAAMMJJ.tar legiclone-bundle-AAAAMMJJ
```

## 4. Installation (côté airgappé, une seule fois)

```sh
mkdir -p legiclone/data legiclone/bundles legiclone/keys && cd legiclone
cp /media/…/legiclone-<version>/{compose.yaml,INSTALL.md} .
cp /media/…/allowed_signers keys/
(cd /media/…/legiclone-<version> && sha256sum -c SHA256SUMS)
docker load -i /media/…/legiclone-<version>/legiclone-image-<version>.tar.gz
```

Si la version n'est pas celle par défaut de `compose.yaml`, exporte `LEGICLONE_VERSION=<version>`.

## 5. Import d'un bundle (côté airgappé, à chaque mise à jour)

```sh
tar -C bundles -xf /media/…/legiclone-bundle-AAAAMMJJ.tar
docker compose stop app                                         # si le service tourne déjà
docker compose --profile airgap run --rm import bundle /bundles/legiclone-bundle-AAAAMMJJ
docker compose up -d app
```

L'import est exécuté **sans réseau** (`network_mode: none`). Il commence par vérifier le bundle :
1. la signature de `SHA256SUMS` (`ssh-keygen -Y verify`, namespace `legiclone-bundle`) ;
2. l'empreinte de chaque fichier ;
3. l'absence de fichier en trop ou manquant ;
4. la cohérence de `MANIFEST.json`.

Ensuite, chaque fonds du bundle est importé dans `data/<fonds>.sqlite` et `data/<fonds>-fts.sqlite` (option `--data-dir` pour un autre répertoire).
Seules les archives nouvelles sont appliquées (la base est reconstruite si l'archive globale est plus récente). Les index et le plein texte sont mis à jour.
Un fonds absent du bundle n'est pas modifié.
Un bundle refusé ne modifie rien : le message `Bundle refusé : …` indique la raison.
Une fois l'import réussi, tu peux supprimer les bundles précédents.

## 6. Service

```sh
docker compose up -d app
```

- Le site web, l'API REST (`/api/legi/…`) et le serveur MCP (`/mcp`) sont servis sur `http://127.0.0.1:8000`.
- Pour écouter sur une autre adresse : `LEGICLONE_PORT=0.0.0.0:8000`. Le contrôle d'accès relève alors du réseau, car LegiClone n'a pas d'authentification.
- Les données sont montées en lecture seule dans le conteneur.
- `docker compose ps` affiche l'état de santé (*healthcheck* sur `/api/corpus`).
- Chaque réponse indique la source DILA et la date du corpus.

### Derrière un reverse proxy

LegiClone n'a pas d'adresse à configurer : les URL affichées (par exemple l'adresse du serveur MCP dans l'aide)
sont construites à partir de la requête reçue. Le proxy doit seulement transmettre le domaine et le schéma d'origine.

1. **Domaine** : le proxy transmet l'en-tête `Host` d'origine. Caddy et Traefik le font par défaut, mais pas nginx.
   Sans cet en-tête, l'aide affiche le nom interne du service (`http://127.0.0.1:8000/mcp`).
2. **Schéma** : le proxy envoie `X-Forwarded-Proto`. LegiClone ne le prend en compte que si le proxy fait partie des
   adresses de confiance de la variable `FORWARDED_ALLOW_IPS` (par défaut, uniquement `127.0.0.1`).
   Or, avec Docker, les requêtes arrivent dans le conteneur depuis la passerelle du réseau Docker, et non depuis `127.0.0.1`.
   Sans cette variable, l'aide affiche `http://` au lieu de `https://`.

Exemple nginx :

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
}
```

Puis, à côté de `compose.yaml`, un fichier `compose.override.yaml` (lu automatiquement par `docker compose`) :

```yaml
services:
  app:
    environment:
      FORWARDED_ALLOW_IPS: "*"
```

`"*"` ne convient que si le port n'est publié que sur `127.0.0.1` (valeur par défaut de `LEGICLONE_PORT`) :
seul un proxy installé sur l'hôte peut alors joindre le service. Si le proxy est lui-même un conteneur, ou si le port est
publié sur une autre adresse, indique plutôt l'IP ou le sous-réseau du proxy (par exemple `172.18.0.0/16`).

Pour vérifier : la page d'aide MCP doit afficher `https://<ton-domaine>/mcp`.

## Vérifier la procédure

`scripts/airgap-test.sh` enchaîne toute la procédure **sans réseau** sur les fixtures de test :
1. clé jetable ;
2. `sync --no-download` ;
3. refus d'un bundle altéré ;
4. `import bundle` ;
5. `serve` ;
6. requêtes vers l'API, le web et MCP.

## Dépannage

| Message | Cause |
|---|---|
| `Échec de sync : Clé de signature introuvable` | clé pas encore créée (§ 1). Si `keys/` existe mais appartient à root, c'est Docker qui l'a créé au montage : `rmdir keys`, puis § 1 |
| `Bundle refusé : Signature du bundle invalide` | clé absente de `keys/allowed_signers`, ou `SHA256SUMS` modifié |
| `Bundle refusé : Empreinte SHA-256 invalide : …` | fichier corrompu pendant le transfert : recopie le bundle |
| `Bundle refusé : Fichiers non signés…` / `Fichiers manquants…` | bundle incomplet ou complété à la main |
| `… n'est pas un répertoire` | archive `.tar` du bundle à extraire d'abord dans `bundles/` |
| image `legiclone:<version>` introuvable | `docker load` non fait, ou `LEGICLONE_VERSION` différent de la version chargée |
| `Permission denied` sur `/data` | `data/` n'appartient pas à l'UID des conteneurs (voir Prérequis) |
| `recherche plein texte indisponible` | index FTS absent ou d'une autre date que la base : relance l'import |
| `Corpus inutilisable … Index LegiClone manquants` | base importée par une version antérieure de LegiClone : réimporte le dernier bundle (les index sont recréés même sans nouvelle archive) |
