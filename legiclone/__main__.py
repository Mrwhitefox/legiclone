"""Ligne de commande : `python -m legiclone import legi [...]`."""

import argparse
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
    args = p.parse_args(argv)

    start = time.monotonic()
    try:
        corpus = import_legi(args.db, args.tarballs, args.fts)
    except LegiImportError as e:
        print(f"Échec de l'import : {e}", file=sys.stderr)
        return 1
    print(f"Import LEGI terminé : corpus du {corpus.corpus_date} ({corpus.last_update}), "
          f"{time.monotonic() - start:.0f} s.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
