"""Extract a small LEGI sample from the DILA global archive, for tests.

Keeps every XML file whose DILA identifier (file name without `.xml`) is listed in the
id file, with its path and mtime unchanged, so that legi.py imports it like the real archive.

Usage (in the `dev` container):
    python scripts/make_legi_fixture.py [--ids tests/fixtures/legi_sample_ids.txt]
        [--archive data/tarballs/Freemium_legi_global_….tar.gz] [--out-dir tests/fixtures]
"""

import argparse
import glob
import os
import re
import sys

import libarchive

ARCHIVE_DATE_RE = re.compile(r"legi_global_(\d{8}-\d{6})\.tar\.gz$", re.IGNORECASE)


def read_ids(path):
    ids = set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            token = line.split("#", 1)[0].strip()
            if token:
                ids.add(token)
    return ids


def find_global_archive(tarballs_dir):
    candidates = sorted(glob.glob(os.path.join(tarballs_dir, "*legi_global_*.tar.gz")))
    if not candidates:
        sys.exit(f"Aucune archive globale LEGI dans {tarballs_dir}")
    return candidates[-1]


def extract(archive_path, ids, out_path):
    found = set()
    kept = 0
    with libarchive.file_writer(out_path, "ustar", "gzip") as writer, \
         libarchive.file_reader(archive_path) as reader:
        for entry in reader:
            path = entry.pathname
            if path.endswith("/") or not path.endswith(".xml"):
                continue
            file_id = path.rsplit("/", 1)[-1][:-4]
            if file_id not in ids:
                continue
            data = b"".join(entry.get_blocks())
            writer.add_file_from_memory(path, len(data), data, permission=0o644, mtime=entry.mtime)
            found.add(file_id)
            kept += 1
    return kept, ids - found


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--ids", default="tests/fixtures/legi_sample_ids.txt")
    p.add_argument("--archive", help="archive globale LEGI (par défaut : la plus récente de data/tarballs)")
    p.add_argument("--tarballs", default="data/tarballs")
    p.add_argument("--out-dir", default="tests/fixtures")
    args = p.parse_args()

    archive_path = args.archive or find_global_archive(args.tarballs)
    m = ARCHIVE_DATE_RE.search(archive_path)
    if not m:
        sys.exit(f"Nom d'archive globale inattendu : {archive_path}")
    out_path = os.path.join(args.out_dir, f"legi_global_{m.group(1)}.tar.gz")

    ids = read_ids(args.ids)
    print(f"Archive source : {os.path.basename(archive_path)} — {len(ids)} identifiants recherchés")
    kept, missing = extract(archive_path, ids, out_path)
    print(f"{kept} fichiers écrits dans {out_path} ({os.path.getsize(out_path)} octets)")
    if missing:
        print("Identifiants introuvables :", ", ".join(sorted(missing)))
        sys.exit(1)


if __name__ == "__main__":
    main()
