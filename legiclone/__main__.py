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
    constit = imp_sub.add_parser("constit", help="importer le fonds CONSTIT depuis un répertoire d'archives, sans vérification")
    constit.add_argument("--db", default=f"{data}/constit.sqlite")
    constit.add_argument("--tarballs", default=f"{data}/tarballs")
    constit.add_argument("--fts", default=f"{data}/constit-fts.sqlite")
    cass = imp_sub.add_parser("cass", help="importer le fonds CASS depuis un répertoire d'archives, sans vérification")
    cass.add_argument("--db", default=f"{data}/cass.sqlite")
    cass.add_argument("--tarballs", default=f"{data}/tarballs")
    cass.add_argument("--fts", default=f"{data}/cass-fts.sqlite")
    jade = imp_sub.add_parser("jade", help="importer le fonds JADE depuis un répertoire d'archives, sans vérification")
    jade.add_argument("--db", default=f"{data}/jade.sqlite")
    jade.add_argument("--tarballs", default=f"{data}/tarballs")
    jade.add_argument("--fts", default=f"{data}/jade-fts.sqlite")
    jorf = imp_sub.add_parser("jorf", help="importer le fonds JORF depuis un répertoire d'archives, sans vérification")
    jorf.add_argument("--db", default=f"{data}/jorf.sqlite")
    jorf.add_argument("--tarballs", default=f"{data}/tarballs")
    jorf.add_argument("--fts", default=f"{data}/jorf-fts.sqlite")
    bundle = imp_sub.add_parser("bundle", help="vérifier un bundle signé puis l'importer (côté airgappé)")
    bundle.add_argument("bundle", help="répertoire du bundle (legiclone-bundle-AAAAMMJJ)")
    signers = os.environ.get("LEGICLONE_ALLOWED_SIGNERS")
    bundle.add_argument("--allowed-signers", default=signers, required=signers is None,
                        help="fichier des signataires autorisés (ssh-keygen ; variable LEGICLONE_ALLOWED_SIGNERS)")
    bundle.add_argument("--data-dir", default=data,
                        help="répertoire des bases de fonds à écrire (<fonds>.sqlite, <fonds>-fts.sqlite)")

    sync = sub.add_parser("sync", help="télécharger les archives DILA et produire un bundle signé (côté connecté)")
    sync.add_argument("--key", required=True, help="clé privée SSH de signature")
    sync.add_argument("--tarballs", default=f"{data}/tarballs")
    sync.add_argument("--out", default=f"{data}/bundles")
    sync.add_argument("--no-download", action="store_true", help="ne rien télécharger, signer les archives présentes")
    sync.add_argument("--fonds", type=_fonds_list,
                      help="fonds du bundle, séparés par des virgules, par ex. legi,constit (défaut : tous)")

    serve = sub.add_parser("serve", help="servir le site web, l'API REST et le serveur MCP")
    serve.add_argument("--data-dir", default=data,
                       help="répertoire des bases de fonds (<fonds>.sqlite, <fonds>-fts.sqlite)")
    serve.add_argument("--db", help="base LEGI à servir (défaut : <data-dir>/legi.sqlite)")
    serve.add_argument("--fts", help="index plein texte LEGI (défaut : <data-dir>/legi-fts.sqlite)")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = p.parse_args(argv)

    if args.command == "serve":
        return _serve(args)
    if args.command == "sync":
        return _sync(args)
    if args.source == "bundle":
        return _import_bundle(args)
    if args.source == "constit":
        return _import_constit(args)
    if args.source == "cass":
        return _import_cass(args)
    if args.source == "jorf":
        return _import_jorf(args)
    if args.source == "jade":
        return _import_jade(args)

    start = time.monotonic()
    try:
        corpus = import_legi(args.db, args.tarballs, args.fts)
    except LegiImportError as e:
        print(f"Échec de l'import : {e}", file=sys.stderr)
        return 1
    print(f"Import LEGI terminé : corpus du {corpus.corpus_date} ({corpus.last_update}), "
          f"{time.monotonic() - start:.0f} s.")
    return 0


def _import_constit(args):
    from legiclone.importers.constit import ConstitImportError, import_constit

    start = time.monotonic()
    try:
        corpus = import_constit(args.db, args.tarballs, args.fts)
    except ConstitImportError as e:
        print(f"Échec de l'import : {e}", file=sys.stderr)
        return 1
    print(f"Import CONSTIT terminé : corpus du {corpus.corpus_date} ({corpus.last_update}), "
          f"{time.monotonic() - start:.0f} s.")
    return 0


def _import_cass(args):
    from legiclone.importers.cass import CassImportError, import_cass

    start = time.monotonic()
    try:
        corpus = import_cass(args.db, args.tarballs, args.fts)
    except CassImportError as e:
        print(f"Échec de l'import : {e}", file=sys.stderr)
        return 1
    print(f"Import CASS terminé : corpus du {corpus.corpus_date} ({corpus.last_update}), "
          f"{time.monotonic() - start:.0f} s.")
    return 0


def _import_jade(args):
    from legiclone.importers.jade import JadeImportError, import_jade

    start = time.monotonic()
    try:
        corpus = import_jade(args.db, args.tarballs, args.fts)
    except JadeImportError as e:
        print(f"Échec de l'import : {e}", file=sys.stderr)
        return 1
    print(f"Import JADE terminé : corpus du {corpus.corpus_date} ({corpus.last_update}), "
          f"{time.monotonic() - start:.0f} s.")
    return 0


def _fonds_list(value):
    from legiclone.bundle import ALL_FONDS

    fonds = list(dict.fromkeys(f.strip().lower() for f in value.split(",") if f.strip()))
    if not fonds or set(fonds) - set(ALL_FONDS):
        raise argparse.ArgumentTypeError(f"fonds attendus parmi {', '.join(ALL_FONDS)} : {value!r}")
    return fonds


def _sync(args):
    from legiclone.bundle import ALL_FONDS, IMPORT_ERRORS, BundleError, build_bundle
    from legiclone.importers.cass import download_cass
    from legiclone.importers.constit import download_constit
    from legiclone.importers.jade import download_jade
    from legiclone.importers.jorf import download_jorf
    from legiclone.importers.legi import download_legi

    downloads = {
        "legi": download_legi, "constit": download_constit, "cass": download_cass, "jade": download_jade,
        "jorf": download_jorf,
    }
    fonds = args.fonds or ALL_FONDS
    try:
        if not args.no_download:
            for name in fonds:
                downloads[name](args.tarballs)
        path = build_bundle(args.tarballs, args.out, args.key, fonds)
    except (BundleError, *IMPORT_ERRORS) as e:
        print(f"Échec de sync : {e}", file=sys.stderr)
        return 1
    print(f"Bundle signé : {path}")
    return 0


def _import_bundle(args):
    from legiclone.bundle import IMPORT_ERRORS, BundleError, import_bundle

    start = time.monotonic()
    try:
        manifest, corpora = import_bundle(args.bundle, args.allowed_signers, args.data_dir)
    except BundleError as e:
        print(f"Bundle refusé : {e}", file=sys.stderr)
        return 1
    except IMPORT_ERRORS as e:
        print(f"Échec de l'import : {e}", file=sys.stderr)
        return 1
    print(f"Bundle vérifié (LegiClone {manifest['legiclone_version']}, créé le {manifest['created_at']}).")
    for corpus in corpora.values():
        print(f"Import {corpus.fonds} terminé : corpus du {corpus.corpus_date} ({corpus.last_update}).")
    print(f"Durée : {time.monotonic() - start:.0f} s.")
    return 0


def _import_jorf(args):
    from legiclone.importers.jorf import JorfImportError, import_jorf

    start = time.monotonic()
    try:
        corpus = import_jorf(args.db, args.tarballs, args.fts)
    except JorfImportError as e:
        print(f"Échec de l'import : {e}", file=sys.stderr)
        return 1
    print(f"Import JORF terminé : corpus du {corpus.corpus_date} ({corpus.last_update}), "
          f"{time.monotonic() - start:.0f} s.")
    return 0


def _serve(args):
    import uvicorn

    from legiclone.api import create_app
    from legiclone.importers.cass import CassImportError
    from legiclone.importers.constit import ConstitImportError
    from legiclone.importers.jade import JadeImportError
    from legiclone.importers.jorf import JorfImportError
    from legiclone.store import Library, NoCorpus

    overrides = {}
    if args.db or args.fts:
        db = args.db or f"{args.data_dir}/legi.sqlite"
        fts = args.fts or f"{args.data_dir}/legi-fts.sqlite"
        overrides["legi"] = (db, fts if os.path.exists(fts) else None)
    try:
        library = Library.from_dir(args.data_dir, overrides)
    except NoCorpus as e:
        print(f"Aucun corpus à servir : {e}", file=sys.stderr)
        return 1
    except (LegiImportError, ConstitImportError, CassImportError, JadeImportError, JorfImportError,
            sqlite3.Error) as e:
        print(f"Corpus inutilisable ({args.data_dir}) : {e}", file=sys.stderr)
        return 1
    for store in library.stores():
        c = store.corpus
        print(f"Fonds {c.fonds} : corpus du {c.corpus_date}.", file=sys.stderr)
        if not store.search_available:
            print(f"Attention : recherche plein texte {c.fonds} indisponible (index absent ou périmé).",
                  file=sys.stderr)
    app = create_app(library, args.host)
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
