"""CASS import: decisions of the Cour de cassation (and Tribunal des conflits) into `cass.sqlite` (ADR 0005).

Reads the DILA `.tar.gz` archives without extracting them (libarchive), one XML file per decision.
The most recent global archive rebuilds the database (into a temporary file, swapped in atomically);
the deltas published after it are then applied in date order, one transaction each. An archive already
applied is skipped, so running the import twice changes nothing. After each import, the `lc_*` indexes
are refreshed and the full-text index is rebuilt into `cass-fts.sqlite` (ADR 0006).
Schema: `docs/data-model.md`, CASS (K1–K5).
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
from legiclone.text import fix_cp1252, fix_double_escaped_entities, html_to_text

FONDS = "CASS"
SCHEMA_VERSION = 1
FTS_SCHEMA_VERSION = 1

# B-tree indexes (ADR 0006). Each one is checked by a query-plan test.
CASS_INDEXES = {
    "lc_decisions_date": "CREATE INDEX IF NOT EXISTS lc_decisions_date ON decisions (date_dec)",
    "lc_decisions_juridiction_date": (
        "CREATE INDEX IF NOT EXISTS lc_decisions_juridiction_date ON decisions (juridiction, date_dec)"
    ),
    "lc_decisions_formation_date": (
        "CREATE INDEX IF NOT EXISTS lc_decisions_formation_date ON decisions (formation, date_dec)"
    ),
    "lc_decisions_numero": "CREATE INDEX IF NOT EXISTS lc_decisions_numero ON decisions (numero)",
    "lc_decisions_ecli": "CREATE INDEX IF NOT EXISTS lc_decisions_ecli ON decisions (ecli)",
    "lc_affaires_numero": "CREATE INDEX IF NOT EXISTS lc_affaires_numero ON affaires (numero)",
    "lc_liens_cible": "CREATE INDEX IF NOT EXISTS lc_liens_cible ON liens (cible_id)",
}

_FTS_SCHEMA = """
CREATE VIRTUAL TABLE decisions_fts USING fts5(
    titre, sommaire, texte,
    id UNINDEXED, numero UNINDEXED, nature UNINDEXED, date_dec UNINDEXED, solution UNINDEXED,
    juridiction UNINDEXED, formation UNINDEXED,
    tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
_FTS_COLUMNS = ("titre", "sommaire", "texte", "id", "numero", "nature", "date_dec", "solution",
                "juridiction", "formation")
# Sommaire entries joined in XML order (the subquery walks the (decision_id, rang) primary key).
_FTS_SOURCE = """
SELECT d.id, d.numero, d.nature, d.date_dec, d.solution, d.juridiction, d.formation, d.titre,
       d.contenu, d.citation_jp,
       (SELECT group_concat(texte, char(10)) FROM
           (SELECT texte FROM sommaires s WHERE s.decision_id = d.id ORDER BY rang))
FROM decisions d
"""

GLOBAL_RE = re.compile(r"cass_global_(\d{8}-\d{6})\.tar\.gz$", re.IGNORECASE)
DELTA_RE = re.compile(r"^CASS_(\d{8}-\d{6})\.tar\.gz$", re.IGNORECASE)
_ID_RE = re.compile(r"JURITEXT\d+")
# A few HTML fields carry a double-escaped line break (`&lt;br/&gt;` in the XML), shown as text otherwise.
_ESCAPED_BR_RE = re.compile(r"&lt;br\s*/?&gt;", re.IGNORECASE)

_SCHEMA = """
CREATE TABLE decisions (
    id           TEXT PRIMARY KEY,
    juridiction  TEXT,
    formation    TEXT,
    nature       TEXT,
    numero       TEXT,
    date_dec     TEXT NOT NULL,
    titre        TEXT,
    solution     TEXT,
    ecli         TEXT,
    publi_bull   TEXT,
    form_dec_att TEXT,
    date_dec_att TEXT,
    president    TEXT,
    avocat_gl    TEXT,
    avocats      TEXT,
    rapporteur   TEXT,
    contenu      TEXT,
    citation_jp  TEXT,
    _archive     TEXT NOT NULL,
    _mtime       INTEGER NOT NULL
);
CREATE TABLE affaires (
    decision_id TEXT NOT NULL,
    numero      TEXT NOT NULL,
    PRIMARY KEY (decision_id, numero)
);
CREATE TABLE sommaires (
    decision_id TEXT NOT NULL,
    rang        INTEGER NOT NULL,
    balise      TEXT NOT NULL,
    type        TEXT,
    sid         TEXT,
    texte       TEXT NOT NULL,
    PRIMARY KEY (decision_id, rang)
);
CREATE TABLE liens (
    decision_id TEXT NOT NULL,
    rang        INTEGER NOT NULL,
    typelien    TEXT NOT NULL,
    cible_id    TEXT,
    date        TEXT,
    texte       TEXT,
    PRIMARY KEY (decision_id, rang)
);
CREATE TABLE archives (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
_COLUMNS = (
    "id", "juridiction", "formation", "nature", "numero", "date_dec", "titre", "solution", "ecli",
    "publi_bull", "form_dec_att", "date_dec_att", "president", "avocat_gl", "avocats", "rapporteur",
    "contenu", "citation_jp", "_archive", "_mtime",
)
_UPSERT = (
    f"INSERT OR REPLACE INTO decisions ({', '.join(_COLUMNS)}) "
    f"VALUES ({', '.join('?' for _ in _COLUMNS)})"
)
_CHILD_TABLES = ("affaires", "sommaires", "liens")
# No DTD, no entity expansion, no network: the archives are untrusted input.
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=True)

_JURI = "META/META_SPEC/META_JURI/"
_JUDI = "META/META_SPEC/META_JURI_JUDI/"


class CassImportError(Exception):
    """The CASS import failed or produced a database LegiClone cannot serve."""


def download_cass(tarballs_dir):
    """Download the missing CASS archives from the DILA server (connected side only, `sync`)."""
    from legiclone.importers.legi import download_dila

    if code := download_dila(tarballs_dir, "/CASS"):
        raise CassImportError(f"Téléchargement des archives CASS impossible (code {code}).")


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
    """Return the corpus info of a CASS database, or raise CassImportError."""
    try:
        meta = dict(conn.execute("SELECT key, value FROM meta"))
    except sqlite3.DatabaseError as e:
        raise CassImportError(f"Base CASS illisible : {e}") from e
    if meta.get("fonds") != FONDS:
        raise CassImportError(f"Ce n'est pas une base CASS (fonds {meta.get('fonds')!r}).")
    if meta.get("schema_version") != str(SCHEMA_VERSION):
        raise CassImportError(
            f"Schéma CASS inattendu : version {meta.get('schema_version')!r}, attendue {SCHEMA_VERSION}."
        )
    if not meta.get("last_update"):
        raise CassImportError("Base CASS sans date de corpus (meta.last_update vide).")
    return CorpusInfo(fonds=FONDS, last_update=meta["last_update"], schema_version=SCHEMA_VERSION)


def import_cass(db_path, tarballs_dir, fts_path):
    """Bring `db_path` up to date with the archives of `tarballs_dir`, then its indexes and full-text index.

    Returns the corpus info. When there is nothing new to apply, neither file is modified.
    """
    db_path = str(db_path)
    latest_global, deltas = find_archives(tarballs_dir)
    current = _current_update(db_path)

    if latest_global and (current is None or latest_global[0] > current):
        _rebuild(db_path, latest_global, deltas)
    elif current is None:
        raise CassImportError(f"Aucune archive globale CASS (*cass_global_*.tar.gz) dans {tarballs_dir}.")
    else:
        conn = sqlite3.connect(db_path)
        try:
            if _apply_deltas(conn, deltas) or _missing_indexes(conn):
                create_indexes(conn)
        finally:
            conn.close()

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        corpus = read_corpus(conn)
    finally:
        conn.close()
    if _fts_update(fts_path) != corpus.last_update:
        build_fts(db_path, fts_path, corpus)
    return corpus


def create_indexes(conn):
    """Create the `lc_*` indexes (idempotent) and refresh the planner statistics."""
    for sql in CASS_INDEXES.values():
        conn.execute(sql)
    conn.execute("ANALYZE")
    conn.commit()


def build_fts(db_path, fts_path, corpus):
    """Rebuild the full-text index from scratch into `fts_path`, atomically (ADR 0006)."""
    fts_path = str(fts_path)
    tmp_path = f"{fts_path}.tmp"
    if os.path.exists(tmp_path):
        os.remove(tmp_path)
    src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    dst = sqlite3.connect(tmp_path)
    try:
        dst.executescript(_FTS_SCHEMA)
        dst.executemany(
            f"INSERT INTO decisions_fts ({', '.join(_FTS_COLUMNS)}) VALUES ({', '.join('?' for _ in _FTS_COLUMNS)})",
            (
                (titre or "", sommaire or "", _decision_text(contenu, citation_jp),
                 id_, numero, nature, date_dec, solution, juridiction, formation)
                for id_, numero, nature, date_dec, solution, juridiction, formation, titre,
                    contenu, citation_jp, sommaire in src.execute(_FTS_SOURCE)
            ),
        )
        dst.executemany(
            "INSERT INTO meta (key, value) VALUES (?, ?)",
            [
                ("fonds", corpus.fonds),
                ("last_update", corpus.last_update),
                ("fts_schema_version", str(FTS_SCHEMA_VERSION)),
                ("built_at", datetime.now(timezone.utc).isoformat(timespec="seconds")),
            ],
        )
        dst.execute("INSERT INTO decisions_fts (decisions_fts) VALUES ('optimize')")
        dst.commit()
    except BaseException:
        dst.close()
        os.remove(tmp_path)
        raise
    finally:
        src.close()
    dst.close()
    os.replace(tmp_path, fts_path)


def _decision_text(contenu, citation_jp):
    return "\n".join(part for part in (html_to_text(contenu), html_to_text(citation_jp)) if part)


def _fts_update(fts_path):
    """Corpus the full-text index was built from, or None if it is missing, stale or unreadable."""
    if not os.path.exists(fts_path):
        return None
    conn = sqlite3.connect(f"file:{fts_path}?mode=ro", uri=True)
    try:
        meta = dict(conn.execute("SELECT key, value FROM meta"))
    except sqlite3.DatabaseError:
        return None
    finally:
        conn.close()
    if meta.get("fonds") != FONDS or meta.get("fts_schema_version") != str(FTS_SCHEMA_VERSION):
        return None
    return meta.get("last_update")


def _missing_indexes(conn):
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    return set(CASS_INDEXES) - names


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
        create_indexes(conn)
    except BaseException:
        conn.close()
        os.remove(tmp_path)
        raise
    conn.close()
    os.replace(tmp_path, db_path)


def _apply_deltas(conn, deltas):
    """Apply, in date order, the deltas newer than the corpus and not applied yet. Returns how many."""
    current = conn.execute("SELECT value FROM meta WHERE key = 'last_update'").fetchone()[0]
    applied = {r[0] for r in conn.execute("SELECT name FROM archives")}
    count = 0
    for date, path in deltas:
        if date > current and path.name not in applied:
            _apply_archive(conn, date, path)
            current = date
            count += 1
    return count


def _apply_archive(conn, date, path):
    """Apply one archive (global or delta) in a single transaction."""
    deleted = []
    with conn:
        with libarchive.file_reader(str(path)) as reader:
            for entry in reader:
                name = entry.pathname
                if name.endswith(".xml"):
                    data = b"".join(entry.get_blocks())
                    _write_decision(conn, _parse_decision(data, name, path.name, entry.mtime))
                elif os.path.basename(name).startswith("liste_suppression"):
                    deleted += _deleted_ids(b"".join(entry.get_blocks()))
        for id_ in deleted:
            _delete_decision(conn, id_)
        conn.execute("INSERT INTO archives (name, applied_at) VALUES (?, ?)",
                     (path.name, datetime.now(timezone.utc).isoformat(timespec="seconds")))
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('last_update', ?)", (date,))


def _delete_decision(conn, id_):
    conn.execute("DELETE FROM decisions WHERE id = ?", (id_,))
    for table in _CHILD_TABLES:
        conn.execute(f"DELETE FROM {table} WHERE decision_id = ?", (id_,))


def _write_decision(conn, parsed):
    """Replace a decision and its child rows (a delta file replaces the whole decision)."""
    row, affaires, sommaires, liens = parsed
    id_ = row[0]
    _delete_decision(conn, id_)
    conn.execute(_UPSERT, row)
    conn.executemany("INSERT INTO affaires (decision_id, numero) VALUES (?, ?)",
                     ((id_, n) for n in affaires))
    conn.executemany(
        "INSERT INTO sommaires (decision_id, rang, balise, type, sid, texte) VALUES (?, ?, ?, ?, ?, ?)",
        ((id_, rang, *s) for rang, s in enumerate(sommaires)),
    )
    conn.executemany(
        "INSERT INTO liens (decision_id, rang, typelien, cible_id, date, texte) VALUES (?, ?, ?, ?, ?, ?)",
        ((id_, rang, *lien) for rang, lien in enumerate(liens)),
    )


def _deleted_ids(data):
    """Identifiers listed in a `liste_suppression_*.dat` file (one object path per line)."""
    ids = []
    for line in data.decode("utf-8").splitlines():
        if m := _ID_RE.search(line.rsplit("/", 1)[-1]):
            ids.append(m.group(0))
    return ids


def _clean(value):
    """Stripped text with cp1252 punctuation repaired; None if absent or empty."""
    if value is None:
        return None
    return fix_cp1252(value.strip()) or None


def _parse_decision(data, name, archive_name, mtime):
    """(decisions row, pourvois, sommaire entries, links) of one XML file."""
    try:
        root = etree.fromstring(data, _PARSER)
    except etree.XMLSyntaxError as e:
        raise CassImportError(f"{archive_name} : XML illisible ({name}) : {e}") from e
    if root.tag != "TEXTE_JURI_JUDI":
        raise CassImportError(f"{archive_name} : racine inattendue {root.tag!r} ({name}).")

    def text(path):
        return _clean(root.findtext(path))

    id_, date_dec = text("META/META_COMMUN/ID"), text(_JURI + "DATE_DEC")
    if not (id_ and date_dec):
        raise CassImportError(f"{archive_name} : ID ou DATE_DEC manquant ({name}).")

    row = (
        id_, text(_JURI + "JURIDICTION"), text(_JUDI + "FORMATION"), text("META/META_COMMUN/NATURE"),
        text(_JURI + "NUMERO"), date_dec, text(_JURI + "TITRE"), text(_JURI + "SOLUTION"),
        text(_JUDI + "ECLI"), text(_JUDI + "PUBLI_BULL"), text(_JUDI + "FORM_DEC_ATT"),
        text(_JUDI + "DATE_DEC_ATT"), text(_JUDI + "PRESIDENT"), text(_JUDI + "AVOCAT_GL"),
        text(_JUDI + "AVOCATS"), text(_JUDI + "RAPPORTEUR"),
        _html(root.find("TEXTE/BLOC_TEXTUEL/CONTENU")),
        _html(root.find("TEXTE/CITATION_JP/CONTENU")),
        archive_name, mtime,
    )
    affaires = list(dict.fromkeys(
        n for el in root.iterfind(_JUDI + "NUMEROS_AFFAIRES/NUMERO_AFFAIRE") if (n := _clean(el.text))
    ))
    sommaires = []
    for el in root.iterfind("TEXTE/SOMMAIRE/*"):
        if el.tag in ("SCT", "ANA") and (texte := _clean("".join(el.itertext()))):
            sommaires.append((el.tag, _clean(el.get("TYPE")), _clean(el.get("ID")), texte))
    liens = [
        (_clean(el.get("typelien")) or "", _clean(el.get("id")), _clean(el.get("datesignatexte")),
         _clean("".join(el.itertext())))
        for el in root.iterfind("LIENS/LIEN")
    ]
    return row, affaires, sommaires, liens


def _inner_html(element):
    """Markup inside `element`, as in the XML file; None if the element is absent or empty."""
    if element is None:
        return None
    parts = [html.escape(element.text or "", quote=False)]
    parts += (etree.tostring(child, encoding="unicode", with_tail=True) for child in element)
    content = "".join(parts)
    return content if content.strip() else None


def _html(element):
    """Inner HTML of `element` with cp1252 punctuation and double-escaped line breaks repaired."""
    content = fix_double_escaped_entities(fix_cp1252(_inner_html(element)))
    return _ESCAPED_BR_RE.sub("<br/>", content) if content else content
