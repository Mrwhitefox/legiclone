"""Extract a small JADE sample from the DILA archives, for tests.

Keeps the XML files of the decisions listed in the sample file (DILA identifier, e.g. `CETATEXT…`,
or case number `NUMERO`, e.g. `412345`), with their path and mtime unchanged.
The most recent delta archive is copied whole if small enough; otherwise a reduced delta of the
same name is written: every non-XML entry (deletion lists) plus the first XML files, unchanged.

Usage (in the `dev` container):
    python scripts/make_jade_fixture.py [--sample tests/fixtures/jade_sample.txt]
        [--archive data/tarballs/Freemium_jade_global_….tar.gz] [--out-dir tests/fixtures]
    python scripts/make_jade_fixture.py --stats   # decisions per court, formation, nature…, with examples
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

GLOBAL_RE = re.compile(r"jade_global_(\d{8}-\d{6})\.tar\.gz$", re.IGNORECASE)
MAX_DELTA_SIZE = 2_000_000
REDUCED_DELTA_XML = 20
EXAMPLES = 3
TOP = 30  # values shown per tally; JADE has hundreds of courts and free-text solutions
CP1252_ENTITY = re.compile(rb"&#1(?:2[89]|[3-5]\d);")
ESCAPED_BR = re.compile(rb"&lt;br", re.IGNORECASE)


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
        sys.exit(f"Aucune {what} JADE dans {tarballs_dir}")
    return candidates[-1]


def text(root, tag):
    return normalize(root.findtext(f".//{tag}") or "")


def case_numbers(root):
    """Case numbers: META_JURI/NUMERO, plus any NUMERO_AFFAIRE (format not yet known for JADE)."""
    values = [normalize(e.text or "") for tag in ("NUMERO", "NUMERO_AFFAIRE") for e in root.iter(tag)]
    return [v for v in values if v]


def decision_keys(file_id, root):
    """Keys under which a decision can be listed: identifier and each case number."""
    return {file_id.upper(), *case_numbers(root)}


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
            root = etree.fromstring(data)
            hits = decision_keys(file_id, root) & wanted
            if not hits:
                continue
            writer.add_file_from_memory(path, len(data), data, permission=0o644, mtime=entry.mtime)
            found |= hits
            kept += 1
            numbers = ", ".join(case_numbers(root)) or "-"
            print(f"  {file_id}  {numbers}  {text(root, 'JURIDICTION')}  {text(root, 'DATE_DEC')}  {path}")
    return kept, wanted - found


def copy_delta(delta, out_dir):
    size = os.path.getsize(delta)
    name = os.path.basename(delta)
    out_path = os.path.join(out_dir, name)
    if size <= MAX_DELTA_SIZE:
        shutil.copy2(delta, out_path)
        print(f"Delta copié : {name} ({size} octets)")
        return
    xml_kept = other_kept = 0
    with libarchive.file_reader(delta) as reader, libarchive.file_writer(out_path, "ustar", "gzip") as writer:
        for entry in reader:
            if not entry.isfile:
                continue
            is_xml = entry.pathname.endswith(".xml")
            if is_xml and xml_kept >= REDUCED_DELTA_XML:
                continue
            data = b"".join(entry.get_blocks())
            writer.add_file_from_memory(entry.pathname, len(data), data, permission=0o644, mtime=entry.mtime)
            if is_xml:
                xml_kept += 1
            else:
                other_kept += 1
                print(f"  delta, fichier non XML conservé : {entry.pathname} ({len(data)} octets)")
    print(f"Delta {name} trop gros ({size} octets) : réduit à {xml_kept} XML + {other_kept} autres fichiers "
          f"({os.path.getsize(out_path)} octets)")


class Tally:
    def __init__(self):
        self.counts = collections.Counter()
        self.examples = collections.defaultdict(list)

    def add(self, key, example):
        self.counts[key] += 1
        if len(self.examples[key]) < EXAMPLES:
            self.examples[key].append(example)

    def show(self, title):
        print(f"\n== {title} ({len(self.counts)} valeurs distinctes)")
        for key, n in self.counts.most_common(TOP):
            print(f"{(key or '-')[:60]:60} {n:8}  ex. : {', '.join(self.examples[key])}")
        if len(self.counts) > TOP:
            rest = sum(n for _, n in self.counts.most_common()[TOP:])
            print(f"{'… (autres)':60} {rest:8}")


def folder(path):
    """Structural folders of a path: without dated folders nor the numbered tree."""
    return "/".join(p for p in path.split("/")[:-1] if not re.search(r"\d\d", p))


def stats(archive_path):
    tallies = collections.defaultdict(Tally)
    tags = collections.Counter()
    longest = []
    total = 0
    for entry, path, file_id in iter_xml(archive_path):
        data = b"".join(entry.get_blocks())
        root = etree.fromstring(data)
        total += 1
        numbers = case_numbers(root)
        example = f"{file_id} ({numbers[0] if numbers else '-'})"
        tags.update({e.tag for e in root.iter() if isinstance(e.tag, str)})

        tallies["Racine XML"].add(root.tag, example)
        tallies["Préfixe de l'identifiant"].add(re.sub(r"\d+$", "", file_id), example)
        tallies["Dossiers"].add(folder(path), example)
        for tag in ("JURIDICTION", "FORMATION", "NATURE", "TYPE_REC", "SOLUTION", "ORIGINE"):
            tallies[tag].add(text(root, tag), example)
        for tag in ("PUBLI_RECUEIL", "PUBLI_BULL"):
            e = root.find(f".//{tag}")
            if e is not None:
                attrs = " ".join(f"{k}={v}" for k, v in sorted(e.attrib.items()))
                tallies[f"{tag} (attributs)"].add(attrs or "(aucun)", example)
        date = text(root, "DATE_DEC")
        tallies["Décennie de DATE_DEC"].add(date[:3] + "0" if len(date) >= 4 else date, example)

        special = tallies["Cas particuliers"]
        if len(numbers) > 1:
            special.add(f"plusieurs numéros ({len(numbers) if len(numbers) < 5 else '5+'})", example)
        if not numbers:
            special.add("aucun numéro", example)
        if not date:
            special.add("DATE_DEC vide ou absente", example)
        contenu = root.find(".//CONTENU")
        length = len("".join(contenu.itertext()).strip()) if contenu is not None else 0
        if length == 0:
            special.add("CONTENU vide ou absent", example)
        longest = sorted([*longest, (length, example)], reverse=True)[:EXAMPLES]
        sommaire = root.find(".//SOMMAIRE")
        if sommaire is not None and not "".join(sommaire.itertext()).strip():
            special.add("SOMMAIRE présent mais vide", example)
        if text(root, "ECLI"):
            special.add("ECLI renseigné", example)
        if CP1252_ENTITY.search(data):
            special.add("entité numérique cp1252 (&#128;–&#159;)", example)
        if ESCAPED_BR.search(data):
            special.add("<br> échappé (&lt;br)", example)

        liens = list(root.iter("LIEN"))
        if liens:
            special.add("au moins un LIEN", example)
        for lien in liens:
            for attr in ("id", "cidtexte"):
                target = re.sub(r"\d+$", "", lien.get(attr) or "")
                tallies["Cibles des LIEN (préfixe)"].add(f"{attr}={target or '-'}", example)
            tallies["LIEN/@typelien"].add(normalize(lien.get("typelien") or ""), example)

    print(f"{total} fichiers XML dans {os.path.basename(archive_path)}")
    for title, tally in tallies.items():
        tally.show(title)
    print("\n== CONTENU le plus long (caractères)")
    for length, example in longest:
        print(f"{length:8}  {example}")
    print("\n== Balises (nombre de fichiers où elles apparaissent)")
    for tag, n in tags.most_common():
        print(f"{tag:40} {n:8}")


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--sample", default="tests/fixtures/jade_sample.txt")
    p.add_argument("--archive", help="archive globale JADE (par défaut : la plus récente de data/tarballs)")
    p.add_argument("--tarballs", default="data/tarballs")
    p.add_argument("--out-dir", default="tests/fixtures")
    p.add_argument("--stats", action="store_true", help="décompte des décisions par juridiction, nature…, sans rien écrire")
    args = p.parse_args()

    archive_path = args.archive or latest(args.tarballs, "*jade_global_*.tar.gz", "archive globale")
    if args.stats:
        stats(archive_path)
        return
    m = GLOBAL_RE.search(archive_path)
    if not m:
        sys.exit(f"Nom d'archive globale inattendu : {archive_path}")
    out_path = os.path.join(args.out_dir, f"jade_global_{m.group(1)}.tar.gz")

    wanted = read_sample(args.sample)
    print(f"Archive source : {os.path.basename(archive_path)} — {len(wanted)} décisions recherchées")
    kept, missing = extract(archive_path, wanted, out_path)
    print(f"{kept} fichiers écrits dans {out_path} ({os.path.getsize(out_path)} octets)")

    copy_delta(latest(args.tarballs, "JADE_*.tar.gz", "archive delta"), args.out_dir)

    if missing:
        print("Introuvables (voir --stats) :", ", ".join(sorted(missing)))
        sys.exit(1)


if __name__ == "__main__":
    main()
