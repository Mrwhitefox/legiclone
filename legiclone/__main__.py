"""Ligne de commande : `python -m legiclone {import,sync,serve} [...]`."""

import argparse
import os
import sqlite3
import sys
import time

from legiclone.importers.legi import LegiImportError, import_legi


def main(argv=None):
    data = os.environ.get("LEGICLONE_DATA_DIR", "data")  # /data dans l'image de production
    p = argparse.ArgumentParser(prog="legiclone", description="Miroir hors ligne des fonds DILA.")
    sub = p.add_subparsers(dest="command", required=True)

    imp = sub.add_parser("import", help="importer un fonds ou un bundle")
    imp_sub = imp.add_subparsers(dest="source", required=True)
    legi = imp_sub.add_parser("legi", help="importer le fonds LEGI depuis un répertoire d'archives, sans vérification")
    legi.add_argument("--db", default=f"{data}/legi.sqlite")
    legi.add_argument("--tarballs", default=f"{data}/tarballs")
    legi.add_argument("--fts", default=f"{data}/legi-fts.sqlite")
    bundle = imp_sub.add_parser("bundle", help="vérifier un bundle signé puis l'importer (côté airgappé)")
    bundle.add_argument("bundle", help="répertoire du bundle (legiclone-bundle-AAAAMMJJ)")
    signers = os.environ.get("LEGICLONE_ALLOWED_SIGNERS")
    bundle.add_argument("--allowed-signers", default=signers, required=signers is None,
                        help="fichier des signataires autorisés (ssh-keygen ; variable LEGICLONE_ALLOWED_SIGNERS)")
    bundle.add_argument("--db", default=f"{data}/legi.sqlite")
    bundle.add_argument("--fts", default=f"{data}/legi-fts.sqlite")

    sync = sub.add_parser("sync", help="télécharger les archives DILA et produire un bundle signé (côté connecté)")
    sync.add_argument("--key", required=True, help="clé privée SSH de signature")
    sync.add_argument("--tarballs", default=f"{data}/tarballs")
    sync.add_argument("--out", default=f"{data}/bundles")
    sync.add_argument("--no-download", action="store_true", help="ne rien télécharger, signer les archives présentes")

    serve = sub.add_parser("serve", help="servir le site web, l'API REST et le serveur MCP")
    serve.add_argument("--db", default=f"{data}/legi.sqlite")
    serve.add_argument("--fts", default=f"{data}/legi-fts.sqlite")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = p.parse_args(argv)

    if args.command == "serve":
        return _serve(args)
    if args.command == "sync":
        return _sync(args)
    if args.source == "bundle":
        return _import_bundle(args)

    start = time.monotonic()
    try:
        corpus = import_legi(args.db, args.tarballs, args.fts)
    except LegiImportError as e:
        print(f"Échec de l'import : {e}", file=sys.stderr)
        return 1
    print(f"Import LEGI terminé : corpus du {corpus.corpus_date} ({corpus.last_update}), "
          f"{time.monotonic() - start:.0f} s.")
    return 0


def _sync(args):
    from legiclone.bundle import BundleError, build_bundle
    from legiclone.importers.legi import download_legi

    try:
        if not args.no_download:
            download_legi(args.tarballs)
        path = build_bundle(args.tarballs, args.out, args.key)
    except (BundleError, LegiImportError) as e:
        print(f"Échec de sync : {e}", file=sys.stderr)
        return 1
    print(f"Bundle signé : {path}")
    return 0


def _import_bundle(args):
    from legiclone.bundle import BundleError, import_bundle

    start = time.monotonic()
    try:
        manifest, corpus = import_bundle(args.bundle, args.allowed_signers, args.db, args.fts)
    except BundleError as e:
        print(f"Bundle refusé : {e}", file=sys.stderr)
        return 1
    except LegiImportError as e:
        print(f"Échec de l'import : {e}", file=sys.stderr)
        return 1
    print(f"Bundle vérifié (LegiClone {manifest['legiclone_version']}, créé le {manifest['created_at']}).")
    print(f"Import LEGI terminé : corpus du {corpus.corpus_date} ({corpus.last_update}), "
          f"{time.monotonic() - start:.0f} s.")
    return 0


def _serve(args):
    import uvicorn

    from legiclone.api import create_app

    try:
        app = create_app(args.db, args.fts, args.host)
    except (LegiImportError, sqlite3.Error) as e:
        print(f"Corpus inutilisable ({args.db}) : {e}", file=sys.stderr)
        return 1
    if not app.state.store.search_available:
        print("Attention : recherche plein texte indisponible (index absent ou périmé).", file=sys.stderr)
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
