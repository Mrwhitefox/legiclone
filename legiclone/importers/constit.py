"""CONSTIT import: decisions of the Conseil constitutionnel into `constit.sqlite` (ADR 0005).

Reads the DILA `.tar.gz` archives without extracting them (libarchive), one XML file per decision.
The most recent global archive rebuilds the database (into a temporary file, swapped in atomically);
the deltas published after it are then applied in date order, one transaction each. An archive already
applied is skipped, so running the import twice changes nothing. Schema: `docs/data-model.md`, CONSTIT.
"""

import html
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import libarchive
from lxml import etree

from legiclone.models import CorpusInfo

FONDS = "CONSTIT"
SCHEMA_VERSION = 1

GLOBAL_RE = re.compile(r"constit_global_(\d{8}-\d{6})\.tar\.gz$", re.IGNORECASE)
DELTA_RE = re.compile(r"^CONSTIT_(\d{8}-\d{6})\.tar\.gz$", re.IGNORECASE)
_ID_RE = re.compile(r"CONSTEXT\d+")
_NO_DATE = "2999-01-01"

_SCHEMA = """
CREATE TABLE decisions (
    id               TEXT PRIMARY KEY,
    nature           TEXT NOT NULL,
    nature_qualifiee TEXT,
    numero           TEXT NOT NULL,
    date_dec         TEXT NOT NULL,
    titre            TEXT,
    juridiction      TEXT,
    solution         TEXT,
    ecli             TEXT,
    nor              TEXT,
    ancien_id        TEXT,
    titre_jo         TEXT,
    url_cc           TEXT,
    loi_def_num      TEXT,
    loi_def_date     TEXT,
    loi_def_nor      TEXT,
    contenu          TEXT NOT NULL,
    saisines         TEXT,
    observations     TEXT,
    _archive         TEXT NOT NULL,
    _mtime           INTEGER NOT NULL
);
CREATE TABLE archives (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
_COLUMNS = (
    "id", "nature", "nature_qualifiee", "numero", "date_dec", "titre", "juridiction", "solution", "ecli",
    "nor", "ancien_id", "titre_jo", "url_cc", "loi_def_num", "loi_def_date", "loi_def_nor",
    "contenu", "saisines", "observations", "_archive", "_mtime",
)
_UPSERT = (
    f"INSERT OR REPLACE INTO decisions ({', '.join(_COLUMNS)}) "
    f"VALUES ({', '.join('?' for _ in _COLUMNS)})"
)
# No DTD, no entity expansion, no network: the archives are untrusted input.
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=True)


class ConstitImportError(Exception):
    """The CONSTIT import failed or produced a database LegiClone cannot serve."""


def find_archives(tarballs_dir):
    """Return (latest global archive or None, deltas sorted by date) as lists of (date, path)."""
    globals_, deltas = [], []
    for path in sorted(Path(tarballs_dir).iterdir()):
        if m := GLOBAL_RE.search(path.name):
            globals_.append((m.group(1), path))
        elif m := DELTA_RE.match(path.name):
            deltas.append((m.group(1), path))
    return (max(globals_) if globals_ else None), sorted(deltas)


def read_corpus(conn):
    """Return the corpus info of a CONSTIT database, or raise ConstitImportError."""
    try:
        meta = dict(conn.execute("SELECT key, value FROM meta"))
    except sqlite3.DatabaseError as e:
        raise ConstitImportError(f"Base CONSTIT illisible : {e}") from e
    if meta.get("fonds") != FONDS:
        raise ConstitImportError(f"Ce n'est pas une base CONSTIT (fonds {meta.get('fonds')!r}).")
    if meta.get("schema_version") != str(SCHEMA_VERSION):
        raise ConstitImportError(
            f"Schéma CONSTIT inattendu : version {meta.get('schema_version')!r}, attendue {SCHEMA_VERSION}."
        )
    if not meta.get("last_update"):
        raise ConstitImportError("Base CONSTIT sans date de corpus (meta.last_update vide).")
    return CorpusInfo(fonds=FONDS, last_update=meta["last_update"], schema_version=SCHEMA_VERSION)


def import_constit(db_path, tarballs_dir):
    """Bring `db_path` up to date with the archives of `tarballs_dir`. Returns the corpus info."""
    db_path = str(db_path)
    latest_global, deltas = find_archives(tarballs_dir)
    current = _current_update(db_path)

    if latest_global and (current is None or latest_global[0] > current):
        _rebuild(db_path, latest_global, deltas)
    elif current is None:
        raise ConstitImportError(f"Aucune archive globale CONSTIT (*constit_global_*.tar.gz) dans {tarballs_dir}.")
    else:
        conn = sqlite3.connect(db_path)
        try:
            _apply_deltas(conn, deltas)
        finally:
            conn.close()

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return read_corpus(conn)
    finally:
        conn.close()


def _current_update(db_path):
    if not os.path.exists(db_path):
        return None
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return read_corpus(conn).last_update
    finally:
        conn.close()


def _rebuild(db_path, global_archive, deltas):
    tmp_path = f"{db_path}.tmp"
    if os.path.exists(tmp_path):
        os.remove(tmp_path)
    conn = sqlite3.connect(tmp_path)
    try:
        conn.executescript(_SCHEMA)
        conn.executemany(
            "INSERT INTO meta (key, value) VALUES (?, ?)",
            [("fonds", FONDS), ("schema_version", str(SCHEMA_VERSION))],
        )
        _apply_archive(conn, *global_archive)
        _apply_deltas(conn, deltas)
    except BaseException:
        conn.close()
        os.remove(tmp_path)
        raise
    conn.close()
    os.replace(tmp_path, db_path)


def _apply_deltas(conn, deltas):
    """Apply, in date order, the deltas newer than the corpus and not applied yet."""
    current = conn.execute("SELECT value FROM meta WHERE key = 'last_update'").fetchone()[0]
    applied = {r[0] for r in conn.execute("SELECT name FROM archives")}
    for date, path in deltas:
        if date > current and path.name not in applied:
            _apply_archive(conn, date, path)
            current = date


def _apply_archive(conn, date, path):
    """Apply one archive (global or delta) in a single transaction."""
    deleted = []
    with conn:
        with libarchive.file_reader(str(path)) as reader:
            for entry in reader:
                name = entry.pathname
                if name.endswith(".xml"):
                    data = b"".join(entry.get_blocks())
                    conn.execute(_UPSERT, _decision_row(data, name, path.name, entry.mtime))
                elif os.path.basename(name).startswith("liste_suppression"):
                    deleted += _deleted_ids(b"".join(entry.get_blocks()))
        conn.executemany("DELETE FROM decisions WHERE id = ?", ((i,) for i in deleted))
        conn.execute("INSERT INTO archives (name, applied_at) VALUES (?, ?)",
                     (path.name, datetime.now(timezone.utc).isoformat(timespec="seconds")))
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('last_update', ?)", (date,))


def _deleted_ids(data):
    """Identifiers listed in a `liste_suppression_*.dat` file (one object path per line)."""
    ids = []
    for line in data.decode("utf-8").splitlines():
        if m := _ID_RE.search(line.rsplit("/", 1)[-1]):
            ids.append(m.group(0))
    return ids


def _decision_row(data, name, archive_name, mtime):
    try:
        root = etree.fromstring(data, _PARSER)
    except etree.XMLSyntaxError as e:
        raise ConstitImportError(f"{archive_name} : XML illisible ({name}) : {e}") from e
    if root.tag != "TEXTE_JURI_CONSTIT":
        raise ConstitImportError(f"{archive_name} : racine inattendue {root.tag!r} ({name}).")

    def text(path):
        value = root.findtext(path)
        return value.strip() or None if value is not None else None

    id_, nature, numero, date_dec = (text(p) for p in (
        "META/META_COMMUN/ID", "META/META_COMMUN/NATURE", "META/META_SPEC/META_JURI/NUMERO",
        "META/META_SPEC/META_JURI/DATE_DEC",
    ))
    if not (id_ and nature and numero and date_dec):
        raise ConstitImportError(f"{archive_name} : ID, NATURE, NUMERO ou DATE_DEC manquant ({name}).")
    contenu = _inner_html(root.find("TEXTE/BLOC_TEXTUEL/CONTENU"))
    if contenu is None:
        raise ConstitImportError(f"{archive_name} : texte de la décision manquant ({name}).")

    loi_def = root.find("META/META_SPEC/META_JURI_CONSTIT/LOI_DEF")
    loi_attr = lambda key: (loi_def.get(key) or "").strip() or None if loi_def is not None else None
    loi_def_date = loi_attr("date")
    loi_def_nor = loi_attr("nor")
    jc = "META/META_SPEC/META_JURI_CONSTIT/"
    return (
        id_, nature, text(jc + "NATURE_QUALIFIEE"), numero, date_dec,
        text("META/META_SPEC/META_JURI/TITRE"), text("META/META_SPEC/META_JURI/JURIDICTION"),
        text("META/META_SPEC/META_JURI/SOLUTION"), text(jc + "ECLI"), text(jc + "NOR"),
        text("META/META_COMMUN/ANCIEN_ID"), text(jc + "TITRE_JO"), text(jc + "URL_CC"),
        loi_attr("num"),
        None if loi_def_date == _NO_DATE else loi_def_date,
        None if loi_def_nor == "SUPPRIME" else loi_def_nor,
        contenu, _inner_html(root.find("TEXTE/SAISINES/CONTENU")),
        _inner_html(root.find("TEXTE/OBSERVATIONS/CONTENU")),
        archive_name, mtime,
    )


def _inner_html(element):
    """Markup inside `element`, as in the XML file; None if the element is absent or empty."""
    if element is None:
        return None
    parts = [html.escape(element.text or "", quote=False)]
    parts += (etree.tostring(child, encoding="unicode", with_tail=True) for child in element)
    content = "".join(parts)
    return content if content.strip() else None
