"""Extract a small CONSTIT sample from the DILA archives, for tests.

Keeps the XML files of the decisions listed in the sample file (decision number + nature,
e.g. `2010-1 QPC`, or DILA identifier `CONSTEXT…`), with their path and mtime unchanged.
The most recent delta archive is copied whole (deltas are small).

Usage (in the `dev` container):
    python scripts/make_constit_fixture.py [--sample tests/fixtures/constit_sample.txt]
        [--archive data/tarballs/Freemium_constit_global_….tar.gz] [--out-dir tests/fixtures]
    python scripts/make_constit_fixture.py --stats   # decisions per nature, with examples
"""

import argparse
import collections
import glob
import os
import re
import shutil
import sys

import libarchive
from lxml import etree

GLOBAL_RE = re.compile(r"constit_global_(\d{8}-\d{6})\.tar\.gz$", re.IGNORECASE)
MAX_DELTA_SIZE = 2_000_000


def normalize(s):
    return " ".join(s.split()).upper()


def read_sample(path):
    keys = set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            token = line.split("#", 1)[0].strip()
            if token:
                keys.add(normalize(token))
    return keys


def latest(tarballs_dir, pattern, what):
    candidates = sorted(glob.glob(os.path.join(tarballs_dir, pattern)))
    if not candidates:
        sys.exit(f"Aucune {what} CONSTIT dans {tarballs_dir}")
    return candidates[-1]


def decision_keys(file_id, data):
    """Keys under which a decision can be listed: identifier, number, number + nature."""
    root = etree.fromstring(data)
    numero = normalize(root.findtext(".//NUMERO") or "")
    nature = normalize(root.findtext(".//NATURE") or "")
    keys = {file_id.upper()}
    if numero:
        keys.add(numero)
        if nature and not numero.endswith(nature):
            keys.add(f"{numero} {nature}")
    return keys, numero, nature


def iter_xml(archive_path):
    with libarchive.file_reader(archive_path) as reader:
        for entry in reader:
            path = entry.pathname
            if path.endswith(".xml"):
                yield entry, path, path.rsplit("/", 1)[-1][:-4]


def extract(archive_path, wanted, out_path):
    found = set()
    kept = 0
    with libarchive.file_writer(out_path, "ustar", "gzip") as writer:
        for entry, path, file_id in iter_xml(archive_path):
            data = b"".join(entry.get_blocks())
            keys, numero, nature = decision_keys(file_id, data)
            hits = keys & wanted
            if not hits:
                continue
            writer.add_file_from_memory(path, len(data), data, permission=0o644, mtime=entry.mtime)
            found |= hits
            kept += 1
            print(f"  {file_id}  {numero} ({nature})  {path}")
    return kept, wanted - found


def stats(archive_path):
    counts = collections.Counter()
    examples = collections.defaultdict(list)
    for entry, path, file_id in iter_xml(archive_path):
        _, numero, nature = decision_keys(file_id, b"".join(entry.get_blocks()))
        suffix = numero.rsplit(" ", 1)[-1] if " " in numero else ""
        key = (nature, suffix)
        counts[key] += 1
        if len(examples[key]) < 3:
            examples[key].append(f"{numero} ({file_id})")
    for (nature, suffix), n in counts.most_common():
        print(f"{nature or '-':12} {suffix or '-':8} {n:6}  ex. : {', '.join(examples[(nature, suffix)])}")


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--sample", default="tests/fixtures/constit_sample.txt")
    p.add_argument("--archive", help="archive globale CONSTIT (par défaut : la plus récente de data/tarballs)")
    p.add_argument("--tarballs", default="data/tarballs")
    p.add_argument("--out-dir", default="tests/fixtures")
    p.add_argument("--stats", action="store_true", help="décompte des décisions par nature, sans rien écrire")
    args = p.parse_args()

    archive_path = args.archive or latest(args.tarballs, "*constit_global_*.tar.gz", "archive globale")
    if args.stats:
        stats(archive_path)
        return
    m = GLOBAL_RE.search(archive_path)
    if not m:
        sys.exit(f"Nom d'archive globale inattendu : {archive_path}")
    out_path = os.path.join(args.out_dir, f"constit_global_{m.group(1)}.tar.gz")

    wanted = read_sample(args.sample)
    print(f"Archive source : {os.path.basename(archive_path)} — {len(wanted)} décisions recherchées")
    kept, missing = extract(archive_path, wanted, out_path)
    print(f"{kept} fichiers écrits dans {out_path} ({os.path.getsize(out_path)} octets)")

    delta = latest(args.tarballs, "CONSTIT_*.tar.gz", "archive delta")
    size = os.path.getsize(delta)
    if size > MAX_DELTA_SIZE:
        print(f"Delta {os.path.basename(delta)} trop gros ({size} octets) : non copié")
    else:
        shutil.copy2(delta, os.path.join(args.out_dir, os.path.basename(delta)))
        print(f"Delta copié : {os.path.basename(delta)} ({size} octets)")

    if missing:
        print("Introuvables (voir --stats) :", ", ".join(sorted(missing)))
        sys.exit(1)


if __name__ == "__main__":
    main()
