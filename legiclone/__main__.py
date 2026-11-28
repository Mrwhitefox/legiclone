"""Ligne de commande : `python -m legiclone import legi [...]`."""

import argparse
import sqlite3
import sys
import time

from legiclone.importers.legi import LegiImportError, import_legi


def main(argv=None):
    p = argparse.ArgumentParser(prog="legiclone", description="Miroir hors ligne des fonds DILA.")
    sub = p.add_subparsers(dest="command", required=True)
    imp = sub.add_parser("import", help="importer un fonds")
    imp_sub = imp.add_subparsers(dest="fonds", required=True)
    legi = imp_sub.add_parser("legi", help="importer le fonds LEGI (legi.py, index, plein texte)")
    legi.add_argument("--db", default="data/legi.sqlite")
    legi.add_argument("--tarballs", default="data/tarballs")
    legi.add_argument("--fts", default="data/legi-fts.sqlite")
    serve = sub.add_parser("serve", help="servir le site web, l'API REST et le serveur MCP")
    serve.add_argument("--db", default="data/legi.sqlite")
    serve.add_argument("--fts", default="data/legi-fts.sqlite")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = p.parse_args(argv)

    if args.command == "serve":
        return _serve(args)

    start = time.monotonic()
    try:
        corpus = import_legi(args.db, args.tarballs, args.fts)
    except LegiImportError as e:
        print(f"Échec de l'import : {e}", file=sys.stderr)
        return 1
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
