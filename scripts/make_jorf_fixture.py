"""Extract a small JORF sample from the DILA archives, for tests.

Keeps every XML file whose identifier, or whose parent text (`CONTEXTE/TEXTE/@cid`), is listed in
the sample file, with its path and mtime unchanged, so that legi.py imports it like the real archive.
JORF stores articles and sections flat (`jorf/global/article/JORF/ARTI/…`), not under their text:
listing a `JORFTEXT…` keeps the whole text (version, structure, articles, sections); listing a
`JORFARTI…` or `JORFCONT…` keeps that file only. The ELI `versions.xml` files (`jorf/global/eli/…`)
citing a listed identifier are kept too, plus one empty `versions.xml` (the global archive has some).
The most recent delta archive is copied whole if small enough; otherwise a reduced delta of the
same name is written: every non-XML entry (deletion lists) plus the first XML files, unchanged.

Usage (in the `dev` container):
    python scripts/make_jorf_fixture.py [--sample tests/fixtures/jorf_sample.txt]
        [--archive data/tarballs/Freemium_jorf_global_….tar.gz] [--out-dir tests/fixtures]
    python scripts/make_jorf_fixture.py --stats [--archive …]   # files per nature, state…, with examples
    python scripts/make_jorf_fixture.py --deltas                # non-XML files (deletion lists) of every delta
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

GLOBAL_RE = re.compile(r"jorf_global_(\d{8}-\d{6})\.tar\.gz$", re.IGNORECASE)
DILA_ID_RE = re.compile(rb"[A-Z]{8}\d{12}")
MAX_DELTA_SIZE = 2_000_000
REDUCED_DELTA_XML = 20
EXAMPLES = 3
TOP = 30
CP1252_ENTITY = re.compile(rb"&#1(?:2[89]|[3-5]\d);")
ESCAPED_BR = re.compile(rb"&lt;br", re.IGNORECASE)
CONTENT_TAGS = ("BLOC_TEXTUEL", "CONTENU", "NOTA", "VISAS", "SIGNATAIRES", "TP", "ABRO", "RECT")


def read_sample(path):
    ids = set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            token = line.split("#", 1)[0].strip()
            if token:
                ids.add(token.upper())
    return ids


def latest(tarballs_dir, pattern, what):
    candidates = sorted(glob.glob(os.path.join(tarballs_dir, pattern)))
    if not candidates:
        sys.exit(f"Aucune {what} JORF dans {tarballs_dir}")
    return candidates[-1]


def parse(data):
    """Parsed XML root, or None for an empty or malformed file (the global archive has some)."""
    try:
        return etree.fromstring(data)
    except etree.XMLSyntaxError:
        return None


def parent_text(root):
    """`cid` of the text a file belongs to (`CONTEXTE/TEXTE`, or the text's own `CID`), or None."""
    texte = root.find("CONTEXTE/TEXTE")
    if texte is not None and texte.get("cid"):
        return texte.get("cid")
    return root.findtext(".//CID") or None


def iter_entries(archive_path):
    with libarchive.file_reader(archive_path) as reader:
        for entry in reader:
            if entry.isfile:
                yield entry, entry.pathname


def extract(archive_path, wanted, out_path, empty=1):
    """Keeps the sample's files, the ELI `versions.xml` files citing a sample identifier,
    and the first `empty` empty or malformed XML files (all of them are ELI `versions.xml`)."""
    per_id = collections.Counter()
    kept = 0
    with libarchive.file_writer(out_path, "ustar", "gzip") as writer:
        for entry, path in iter_entries(archive_path):
            if not path.endswith(".xml"):
                continue
            file_id = path.rsplit("/", 1)[-1][:-4].upper()
            data = b"".join(entry.get_blocks())
            root = parse(data)
            if root is None:
                if empty <= 0:
                    continue
                empty -= 1
                hits = {"(XML vide ou invalide)"}
                print(f"  XML vide ou invalide conservé : {path} ({len(data)} octets)")
            elif "/eli/" in path:
                hits = {i.decode() for i in DILA_ID_RE.findall(data)} & wanted
                hits = {f"{h} (ELI)" for h in hits}
            else:
                hits = {file_id, (parent_text(root) or "").upper()} & wanted
            if not hits:
                continue
            writer.add_file_from_memory(path, len(data), data, permission=0o644, mtime=entry.mtime)
            per_id.update(hits)
            kept += 1
    for file_id in sorted(per_id):
        print(f"  {file_id}  {per_id[file_id]} fichier(s)")
    return kept, wanted - {k.removesuffix(" (ELI)") for k in per_id}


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
            print(f"{key or '-':60} {n:9}  ex. : {', '.join(self.examples[key])}")
        if len(self.counts) > TOP:
            rest = sum(n for _, n in self.counts.most_common()[TOP:])
            print(f"{'… (autres)':60} {rest:9}")


def folder(path):
    """Structural folders of a path: without dated folders, identifiers nor the numbered tree."""
    return "/".join(p for p in path.split("/")[:-1] if not re.search(r"\d\d", p))


def first_text(root, tag):
    return " ".join((root.findtext(f".//{tag}") or "").split())


def decade(date):
    return date[:3] + "0" if len(date) >= 4 else (date or "-")


def stats(archive_path):
    tallies = collections.defaultdict(Tally)
    tags = collections.Counter()
    articles_per_text = collections.Counter()
    texts = {}  # text id -> example, for texts seen through a TEXTE_VERSION file
    total = 0
    for entry, path in iter_entries(archive_path):
        if not path.endswith(".xml"):
            data = b"".join(entry.get_blocks())
            tallies["Fichiers non XML"].add(folder(path) + "/" + path.rsplit("/", 1)[-1], f"{len(data)} octets")
            continue
        data = b"".join(entry.get_blocks())
        total += 1
        file_id = path.rsplit("/", 1)[-1][:-4]
        root = parse(data)
        if root is None:
            tallies["XML vide ou invalide"].add(f"{folder(path)} ({len(data)} octets)", file_id)
            continue
        text_id = parent_text(root)
        example = f"{file_id} ({text_id or '-'})"
        kind = root.tag
        tags.update({e.tag for e in root.iter() if isinstance(e.tag, str)})

        tallies["Racine XML"].add(kind, example)
        tallies["Préfixe de l'identifiant"].add(re.sub(r"\d+$", "", file_id), example)
        tallies["Dossiers"].add(folder(path), example)
        tallies["NATURE"].add(f"{kind} {first_text(root, 'NATURE')}", example)
        etat = first_text(root, "ETAT")
        if etat or kind in ("TEXTE_VERSION", "ARTICLE"):
            tallies["ETAT"].add(f"{kind} {etat or '(vide)'}", example)
        for tag in ("DATE_TEXTE", "DATE_PUBLI"):
            if root.find(f".//{tag}") is not None:
                tallies[f"Décennie de {tag}"].add(f"{kind} {decade(first_text(root, tag))}", example)
        origine = first_text(root, "ORIGINE_PUBLI")
        if origine:
            tallies["ORIGINE_PUBLI"].add(origine, example)

        special = tallies["Cas particuliers"]
        for tag in ("DATE_DEBUT", "DATE_FIN", "DATE_TEXTE", "DATE_PUBLI"):
            value = first_text(root, tag)
            if value.startswith("2999"):
                special.add(f"{kind} {tag} = {value}", example)
        if kind == "TEXTE_VERSION":
            texts[text_id or file_id] = example
            for tag in ("NOR", "NUM"):
                special.add(f"TEXTE_VERSION {tag} {'renseigné' if first_text(root, tag) else 'vide ou absent'}", example)
        if kind == "ARTICLE":
            if text_id:
                articles_per_text[text_id] += 1
            if not first_text(root, "NUM"):
                special.add("ARTICLE NUM vide ou absent", example)
        if kind in ("ARTICLE", "SECTION_TA") and not text_id:
            special.add(f"{kind} sans texte parent (CONTEXTE/TEXTE/@cid)", example)
        if CP1252_ENTITY.search(data):
            special.add(f"{kind} entité numérique cp1252 (&#128;–&#159;)", example)
        if ESCAPED_BR.search(data):
            special.add(f"{kind} <br> échappé (&lt;br)", example)

        for tag in CONTENT_TAGS:
            for block in root.iter(tag):
                for e in block.iterdescendants():
                    if isinstance(e.tag, str):
                        tallies["Balises HTML dans les contenus"].add(f"{tag}/{e.tag.lower()}", example)

        for lien in root.iter("LIEN"):
            for attr in ("id", "cidtexte"):
                target = re.sub(r"\d+$", "", lien.get(attr) or "")
                tallies["Cibles des LIEN (préfixe)"].add(f"{kind} {attr}={target or '-'}", example)
            tallies["LIEN/@typelien"].add(f"{lien.get('typelien') or '-'} ({lien.get('sens') or '-'})", example)
        if kind == "JORFCONT" or file_id.startswith("JORFCONT"):
            n = sum(1 for _ in root.iter("LIEN_TXT"))
            special.add(f"conteneur avec {'0' if n == 0 else '1-9' if n < 10 else '10-99' if n < 100 else '100+'} LIEN_TXT", example)

    print(f"{total} fichiers XML dans {os.path.basename(archive_path)}")
    for title, tally in tallies.items():
        tally.show(title)
    print("\n== Textes ayant le plus d'articles")
    for text_id, n in articles_per_text.most_common(EXAMPLES * 2):
        print(f"{n:8}  {text_id}")
    without = [t for t in texts if t not in articles_per_text]
    print(f"\n== Textes (TEXTE_VERSION) sans article : {len(without)} sur {len(texts)}"
          f"  ex. : {', '.join(texts[t] for t in without[:EXAMPLES])}")
    print("\n== Balises (nombre de fichiers où elles apparaissent)")
    for tag, n in tags.most_common():
        print(f"{tag:40} {n:9}")


def deltas(tarballs_dir):
    """Lists the non-XML files of every delta (deletion lists), without parsing the XML."""
    for delta in sorted(glob.glob(os.path.join(tarballs_dir, "JORF_*.tar.gz"))):
        xml = 0
        others = []
        for entry, path in iter_entries(delta):
            if path.endswith(".xml"):
                xml += 1
            else:
                data = b"".join(entry.get_blocks())
                others.append(f"{path} ({len(data)} octets, {data.count(b'\n')} lignes)")
        print(f"{os.path.basename(delta)} : {xml} XML, {len(others)} autres fichiers")
        for other in others:
            print(f"    {other}")


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--sample", default="tests/fixtures/jorf_sample.txt")
    p.add_argument("--archive", help="archive JORF (par défaut : la globale la plus récente de data/tarballs)")
    p.add_argument("--tarballs", default="data/tarballs")
    p.add_argument("--out-dir", default="tests/fixtures")
    p.add_argument("--stats", action="store_true", help="décompte des fichiers par nature, état…, sans rien écrire")
    p.add_argument("--deltas", action="store_true", help="fichiers non XML (listes de suppression) de chaque delta")
    args = p.parse_args()

    if args.deltas:
        deltas(args.tarballs)
        return
    archive_path = args.archive or latest(args.tarballs, "*jorf_global_*.tar.gz", "archive globale")
    if args.stats:
        stats(archive_path)
        return
    m = GLOBAL_RE.search(archive_path)
    if not m:
        sys.exit(f"Nom d'archive globale inattendu : {archive_path}")
    out_path = os.path.join(args.out_dir, f"jorf_global_{m.group(1)}.tar.gz")

    wanted = read_sample(args.sample)
    print(f"Archive source : {os.path.basename(archive_path)} — {len(wanted)} identifiants recherchés")
    kept, missing = extract(archive_path, wanted, out_path)
    print(f"{kept} fichiers écrits dans {out_path} ({os.path.getsize(out_path)} octets)")

    copy_delta(latest(args.tarballs, "JORF_*.tar.gz", "archive delta"), args.out_dir)

    if missing:
        print("Introuvables (voir --stats) :", ", ".join(sorted(missing)))
        sys.exit(1)


if __name__ == "__main__":
    main()
