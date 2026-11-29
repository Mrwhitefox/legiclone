"""JORF import: texts published in the Journal officiel into `jorf.sqlite` (ADR 0005, 0009).

Reads the DILA `.tar.gz` archives without extracting them (libarchive). The archive is flat: one XML file per
object (text structure `TEXTELR`, text version `TEXTE_VERSION`, `ARTICLE`, `SECTION_TA`, Journal officiel `JO`),
dispatched by its root element; the `eli/` files are ignored. The most recent global archive rebuilds the database
(into a temporary file, swapped in atomically); the deltas published after it are then applied in date order,
one transaction each. An archive already applied is skipped, so running the import twice changes nothing.
After each import, the `lc_*` indexes are refreshed and the full-text index is rebuilt into `jorf-fts.sqlite`
(ADR 0006). The indexes used to replace an object's dependent rows are created with the schema, before the import.
JORF has no state nor validity dates (ADR 0009): published texts only, dated by their publication.
Schema: `docs/data-model.md`, JORF (O1–O5).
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

FONDS = "JORF"
SCHEMA_VERSION = 1
FTS_SCHEMA_VERSION = 1


def _index(name, table, columns, where=""):
    return f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({columns}){f' WHERE {where}' if where else ''}"


JORF_INDEXES = {
    "lc_articles_cid": _index("lc_articles_cid", "articles", "cid"),
    "lc_sections_cid": _index("lc_sections_cid", "sections", "cid"),
    "lc_sommaires_root": _index("lc_sommaires_root", "sommaires", "cid, position", "parent IS NULL"),
    "lc_sommaires_parent": _index("lc_sommaires_parent", "sommaires", "parent, position"),
    "lc_sommaires_source": _index("lc_sommaires_source", "sommaires", "_source"),
    "lc_textes_nor": _index("lc_textes_nor", "textes", "nor"),
    "lc_textes_nature_num": _index("lc_textes_nature_num", "textes", "nature, num"),
    "lc_textes_date_id": _index("lc_textes_date_id", "textes", "date_publi, id"),  # latest texts, ties by id
    "lc_conteneurs_date": _index("lc_conteneurs_date", "conteneurs", "date_publi"),
    "lc_conteneurs_sommaires": _index("lc_conteneurs_sommaires", "conteneurs_sommaires", "conteneur, position"),
    "lc_conteneurs_texte": _index("lc_conteneurs_texte", "conteneurs_sommaires", "texte_id"),
    "lc_versions_jorf": _index("lc_versions_jorf", "versions_legi", "jorf_id"),
    "lc_versions_legi": _index("lc_versions_legi", "versions_legi", "legi_id"),
    "lc_liens_src": _index("lc_liens_src", "liens", "src_id"),
}
# Indexes on the keys of the dependent rows each file replaces (`_write_object`): created with the schema,
# otherwise every file of the global archive would scan these tables.
_DELETE_INDEXES = ("lc_sommaires_source", "lc_conteneurs_sommaires", "lc_versions_jorf", "lc_liens_src")
_OBSOLETE_INDEXES = ("lc_textes_date",)  # replaced by lc_textes_date_id

_FTS_SCHEMA = """
CREATE VIRTUAL TABLE articles_fts USING fts5(
    num, texte,
    id UNINDEXED, cid UNINDEXED, nature UNINDEXED, date_publi UNINDEXED,
    tokenize = 'unicode61 remove_diacritics 2'
);
CREATE VIRTUAL TABLE textes_fts USING fts5(
    titre, texte,
    id UNINDEXED, nature UNINDEXED, nor UNINDEXED, date_publi UNINDEXED,
    tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
_ARTICLES_FTS_SOURCE = """
SELECT a.num, a.contenu, a.id, a.cid, t.nature, t.date_publi
FROM articles a LEFT JOIN textes t ON t.id = a.cid
"""
_TEXTES_FTS_SOURCE = "SELECT coalesce(titre_full, titre), notice, id, nature, nor, date_publi FROM textes"

GLOBAL_RE = re.compile(r"jorf_global_(\d{8}-\d{6})\.tar\.gz$", re.IGNORECASE)
DELTA_RE = re.compile(r"^JORF_(\d{8}-\d{6})\.tar\.gz$", re.IGNORECASE)
_ID_RE = re.compile(r"JORF(?:TEXT|ARTI|SCTA|CONT)\d+")
# A few HTML fields carry an escaped line break (`&lt;br/&gt;` in the XML), shown as text otherwise.
_ESCAPED_BR_RE = re.compile(r"&lt;br\s*/?&gt;", re.IGNORECASE)
# Placeholder date DILA uses for "unknown" or "no end".
_SENTINEL_DATE = "2999-01-01"

_SCHEMA = """
CREATE TABLE textes (
    id            TEXT PRIMARY KEY,
    nature        TEXT,
    num           TEXT,
    nor           TEXT,
    titre         TEXT,
    titre_full    TEXT,
    date_texte    TEXT,
    date_publi    TEXT,
    num_parution  TEXT,
    num_sequence  TEXT,
    origine_publi TEXT,
    autorite      TEXT,
    ministere     TEXT,
    id_eli        TEXT,
    mcs_txt       TEXT,
    notice        TEXT,
    visas         TEXT,
    signataires   TEXT,
    tp            TEXT,
    abro          TEXT,
    rect          TEXT,
    sm            TEXT,
    _archive      TEXT NOT NULL,
    _mtime        INTEGER NOT NULL
);
CREATE TABLE articles (
    id       TEXT PRIMARY KEY,
    cid      TEXT NOT NULL,
    num      TEXT,
    type     TEXT,
    id_eli   TEXT,
    contenu  TEXT,
    _archive TEXT NOT NULL,
    _mtime   INTEGER NOT NULL
);
CREATE TABLE sections (
    id          TEXT PRIMARY KEY,
    cid         TEXT NOT NULL,
    titre       TEXT,
    commentaire TEXT,
    _archive    TEXT NOT NULL,
    _mtime      INTEGER NOT NULL
);
CREATE TABLE sommaires (
    cid      TEXT NOT NULL,
    parent   TEXT,
    element  TEXT NOT NULL,
    position INTEGER NOT NULL,
    niveau   INTEGER,
    num      TEXT,
    _source  TEXT NOT NULL
);
CREATE TABLE conteneurs (
    id         TEXT PRIMARY KEY,
    titre      TEXT,
    num        TEXT,
    date_publi TEXT,
    id_eli     TEXT,
    _archive   TEXT NOT NULL,
    _mtime     INTEGER NOT NULL
);
CREATE TABLE conteneurs_sommaires (
    conteneur       TEXT NOT NULL,
    position        INTEGER NOT NULL,
    parent_position INTEGER,
    niveau          INTEGER,
    titre           TEXT,
    texte_id        TEXT
);
CREATE TABLE versions_legi (
    jorf_id TEXT NOT NULL,
    legi_id TEXT NOT NULL,
    etat    TEXT,
    debut   TEXT,
    fin     TEXT,
    num     TEXT
);
CREATE TABLE liens (
    src_id       TEXT NOT NULL,
    typelien     TEXT,
    sens         TEXT,
    dst_cid      TEXT,
    dst_id       TEXT,
    dst_nor      TEXT,
    dst_num      TEXT,
    dst_numtexte TEXT,
    dst_date     TEXT,
    dst_nature   TEXT,
    dst_titre    TEXT
);
CREATE TABLE archives (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

# HTML blocks of TEXTE_VERSION, each under `<BLOC>/CONTENU`, stored in the column of the same name.
_HTML_BLOCKS = ("NOTICE", "VISAS", "SIGNATAIRES", "TP", "ABRO", "RECT", "SM")
_LIEN_COLUMNS = ("src_id", "typelien", "sens", "dst_cid", "dst_id", "dst_nor", "dst_num", "dst_numtexte",
                 "dst_date", "dst_nature", "dst_titre")
# No DTD, no entity expansion, no network: the archives are untrusted input.
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=True)

_COMMUN = "META/META_COMMUN/"
_CHRONICLE = "META/META_SPEC/META_TEXTE_CHRONICLE/"
_TEXTE_VERSION = "META/META_SPEC/META_TEXTE_VERSION/"


class JorfImportError(Exception):
    """The JORF import failed or produced a database LegiClone cannot serve."""


def download_jorf(tarballs_dir):
    """Download the missing JORF archives from the DILA server (connected side only, `sync`)."""
    from legiclone.importers.legi import download_dila

    if code := download_dila(tarballs_dir, "/JORF"):
        raise JorfImportError(f"Téléchargement des archives JORF impossible (code {code}).")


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
    """Return the corpus info of a JORF database, or raise JorfImportError."""
    try:
        meta = dict(conn.execute("SELECT key, value FROM meta"))
    except sqlite3.DatabaseError as e:
        raise JorfImportError(f"Base JORF illisible : {e}") from e
    if meta.get("fonds") != FONDS:
        raise JorfImportError(f"Ce n'est pas une base JORF (fonds {meta.get('fonds')!r}).")
    if meta.get("schema_version") != str(SCHEMA_VERSION):
        raise JorfImportError(
            f"Schéma JORF inattendu : version {meta.get('schema_version')!r}, attendue {SCHEMA_VERSION}."
        )
    if not meta.get("last_update"):
        raise JorfImportError("Base JORF sans date de corpus (meta.last_update vide).")
    return CorpusInfo(fonds=FONDS, last_update=meta["last_update"], schema_version=SCHEMA_VERSION)


def import_jorf(db_path, tarballs_dir, fts_path):
    """Bring `db_path` up to date with the archives of `tarballs_dir`, then its indexes and full-text index.

    Returns the corpus info. When there is nothing new to apply, neither file is modified.
    """
    db_path = str(db_path)
    latest_global, deltas = find_archives(tarballs_dir)
    current = _current_update(db_path)

    if latest_global and (current is None or latest_global[0] > current):
        _rebuild(db_path, latest_global, deltas)
    elif current is None:
        raise JorfImportError(f"Aucune archive globale JORF (*jorf_global_*.tar.gz) dans {tarballs_dir}.")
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
    """Create the `lc_*` indexes (idempotent), drop the obsolete ones and refresh the planner statistics."""
    for name in _OBSOLETE_INDEXES:
        conn.execute(f"DROP INDEX IF EXISTS {name}")
    for sql in JORF_INDEXES.values():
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
            "INSERT INTO articles_fts (num, texte, id, cid, nature, date_publi) VALUES (?, ?, ?, ?, ?, ?)",
            ((num or "", html_to_text(contenu), *rest) for num, contenu, *rest in src.execute(_ARTICLES_FTS_SOURCE)),
        )
        dst.executemany(
            "INSERT INTO textes_fts (titre, texte, id, nature, nor, date_publi) VALUES (?, ?, ?, ?, ?, ?)",
            ((titre or "", html_to_text(notice), *rest) for titre, notice, *rest in src.execute(_TEXTES_FTS_SOURCE)),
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
        for table in ("articles_fts", "textes_fts"):
            dst.execute(f"INSERT INTO {table} ({table}) VALUES ('optimize')")
        dst.commit()
    except BaseException:
        dst.close()
        os.remove(tmp_path)
        raise
    finally:
        src.close()
    dst.close()
    os.replace(tmp_path, fts_path)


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
    return set(JORF_INDEXES) - names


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
        for name in _DELETE_INDEXES:
            conn.execute(JORF_INDEXES[name])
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
                base = os.path.basename(name)
                if base.startswith("liste_suppression"):
                    deleted += _deleted_ids(b"".join(entry.get_blocks()))
                elif name.endswith(".xml") and "/eli/" not in f"/{name}":
                    data = b"".join(entry.get_blocks())
                    _write_object(conn, _parse(data, name, path.name), path.name, entry.mtime)
        for id_ in deleted:
            _delete_object(conn, id_)
        conn.execute("INSERT INTO archives (name, applied_at) VALUES (?, ?)",
                     (path.name, datetime.now(timezone.utc).isoformat(timespec="seconds")))
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('last_update', ?)", (date,))


# Writing and deleting objects

def _delete_object(conn, id_):
    """Delete an object and its dependent rows, according to its identifier prefix."""
    if id_.startswith("JORFTEXT"):
        conn.execute("DELETE FROM textes WHERE id = ?", (id_,))
        conn.execute("DELETE FROM sommaires WHERE _source = ?", (f"struct/{id_}",))
        conn.execute("DELETE FROM versions_legi WHERE jorf_id = ?", (id_,))
        conn.execute("DELETE FROM liens WHERE src_id = ?", (id_,))
    elif id_.startswith("JORFARTI"):
        conn.execute("DELETE FROM articles WHERE id = ?", (id_,))
        conn.execute("DELETE FROM versions_legi WHERE jorf_id = ?", (id_,))
    elif id_.startswith("JORFSCTA"):
        conn.execute("DELETE FROM sections WHERE id = ?", (id_,))
        conn.execute("DELETE FROM sommaires WHERE _source = ?", (f"section_ta/{id_}",))
    elif id_.startswith("JORFCONT"):
        conn.execute("DELETE FROM conteneurs WHERE id = ?", (id_,))
        conn.execute("DELETE FROM conteneurs_sommaires WHERE conteneur = ?", (id_,))


def _upsert_texte(conn, values, archive_name, mtime):
    """Insert a text, or update only the columns of `values` (the two files of a text share a row)."""
    columns = (*values, "_archive", "_mtime")
    updates = ", ".join(f"{c} = excluded.{c}" for c in columns if c != "id")
    conn.execute(
        f"INSERT INTO textes ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)}) "
        f"ON CONFLICT (id) DO UPDATE SET {updates}",
        (*values.values(), archive_name, mtime),
    )


def _insert_sommaire(conn, cid, parent, source, entries):
    conn.executemany(
        "INSERT INTO sommaires (cid, parent, element, position, niveau, num, _source) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ((cid, parent, element, position, niveau, num, source)
         for position, (element, niveau, num) in enumerate(entries)),
    )


def _insert_versions(conn, jorf_id, versions):
    conn.executemany(
        "INSERT INTO versions_legi (jorf_id, legi_id, etat, debut, fin, num) VALUES (?, ?, ?, ?, ?, ?)",
        ((jorf_id, *v) for v in versions),
    )


def _write_object(conn, parsed, archive_name, mtime):
    """Replace one object and its dependent rows (a delta file replaces the whole object)."""
    kind, id_ = parsed["kind"], parsed["id"]
    if kind == "TEXTELR":
        _upsert_texte(conn, {"id": id_, **parsed["texte"]}, archive_name, mtime)
        source = f"struct/{id_}"
        conn.execute("DELETE FROM sommaires WHERE _source = ?", (source,))
        _insert_sommaire(conn, id_, None, source, parsed["sommaire"])
        conn.execute("DELETE FROM versions_legi WHERE jorf_id = ?", (id_,))
        _insert_versions(conn, id_, parsed["versions"])
    elif kind == "TEXTE_VERSION":
        _upsert_texte(conn, {"id": id_, **parsed["texte"]}, archive_name, mtime)
        conn.execute("DELETE FROM liens WHERE src_id = ?", (id_,))
        conn.executemany(
            f"INSERT INTO liens ({', '.join(_LIEN_COLUMNS)}) VALUES ({', '.join('?' for _ in _LIEN_COLUMNS)})",
            ((id_, *lien) for lien in parsed["liens"]),
        )
    elif kind == "ARTICLE":
        conn.execute(
            "INSERT OR REPLACE INTO articles (id, cid, num, type, id_eli, contenu, _archive, _mtime) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (id_, *parsed["row"], archive_name, mtime),
        )
        conn.execute("DELETE FROM versions_legi WHERE jorf_id = ?", (id_,))
        _insert_versions(conn, id_, parsed["versions"])
    elif kind == "SECTION_TA":
        cid = parsed["row"][0]
        conn.execute(
            "INSERT OR REPLACE INTO sections (id, cid, titre, commentaire, _archive, _mtime) VALUES (?, ?, ?, ?, ?, ?)",
            (id_, *parsed["row"], archive_name, mtime),
        )
        source = f"section_ta/{id_}"
        conn.execute("DELETE FROM sommaires WHERE _source = ?", (source,))
        _insert_sommaire(conn, cid, id_, source, parsed["sommaire"])
    else:  # JO
        conn.execute(
            "INSERT OR REPLACE INTO conteneurs (id, titre, num, date_publi, id_eli, _archive, _mtime) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (id_, *parsed["row"], archive_name, mtime),
        )
        conn.execute("DELETE FROM conteneurs_sommaires WHERE conteneur = ?", (id_,))
        conn.executemany(
            "INSERT INTO conteneurs_sommaires (conteneur, position, parent_position, niveau, titre, texte_id) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ((id_, *row) for row in parsed["sommaire"]),
        )


def _deleted_ids(data):
    """Identifiers listed in a `liste_suppression_*.dat` file (one object path per line)."""
    ids = []
    for line in data.decode("utf-8").splitlines():
        if m := _ID_RE.search(line.rsplit("/", 1)[-1]):
            ids.append(m.group(0))
    return ids


# Parsing

def _clean(value):
    """Stripped text with cp1252 punctuation repaired; None if absent or empty."""
    if value is None:
        return None
    return fix_cp1252(value.strip()) or None


def _date(value):
    """A date `AAAA-MM-JJ`, or None if absent, empty or the `2999-01-01` placeholder."""
    value = _clean(value)
    return None if value == _SENTINEL_DATE else value


def _int(value):
    value = _clean(value)
    return int(value) if value and value.isdigit() else None


def _parse(data, name, archive_name):
    """Parse one XML file into a dict: `kind` (root element), `id`, and the rows of its kind."""
    try:
        root = etree.fromstring(data, _PARSER)
    except etree.XMLSyntaxError as e:
        raise JorfImportError(f"{archive_name} : XML illisible ({name}) : {e}") from e
    parser = _PARSERS.get(root.tag)
    if parser is None:
        raise JorfImportError(f"{archive_name} : racine inattendue {root.tag!r} ({name}).")
    id_ = _clean(root.findtext("ID" if root.tag == "SECTION_TA" else _COMMUN + "ID"))
    if not id_:
        raise JorfImportError(f"{archive_name} : ID manquant ({name}).")
    parsed = {"kind": root.tag, "id": id_, **parser(root)}
    if root.tag in ("ARTICLE", "SECTION_TA") and not parsed["row"][0]:
        raise JorfImportError(f"{archive_name} : texte parent (CONTEXTE/TEXTE/@cid) manquant ({name}).")
    return parsed


def _versions_legi(root, tag):
    """(legi_id, etat, debut, fin, num) of the LEGI versions listed in VERSIONS (consolidated text or article)."""
    return [
        (legi_id, _clean(el.get("etat")), _date(el.get("debut")), _date(el.get("fin")), _clean(el.get("num")))
        for el in root.iterfind(f"VERSIONS/VERSION/{tag}")
        if (legi_id := _clean(el.get("id"))) and legi_id.startswith("LEGI")
    ]


def _structure(container):
    """Table-of-contents entries (element, niveau, num) of a STRUCT or STRUCTURE_TA, in XML order.

    Only the sections of the highest level are kept: lower ones belong to their parent section's structure.
    """
    links = [el for el in container if el.tag in ("LIEN_ART", "LIEN_SECTION_TA")] if container is not None else []
    levels = [n for el in links if el.tag == "LIEN_SECTION_TA" and (n := _int(el.get("niv"))) is not None]
    top = min(levels, default=None)
    entries = []
    for el in links:
        element = _clean(el.get("id"))
        if not element:
            continue
        if el.tag == "LIEN_ART":
            entries.append((element, None, _clean(el.get("num"))))
        else:
            niveau = _int(el.get("niv"))
            if niveau is None or niveau == top:
                entries.append((element, niveau, None))
    return entries


def _parse_textelr(root):
    def text(path):
        return _clean(root.findtext(path))

    texte = {
        "nature": text(_COMMUN + "NATURE"),
        "num": text(_CHRONICLE + "NUM"),
        "nor": text(_CHRONICLE + "NOR"),
        "date_texte": _date(root.findtext(_CHRONICLE + "DATE_TEXTE")),
        "date_publi": _date(root.findtext(_CHRONICLE + "DATE_PUBLI")),
        "num_parution": text(_CHRONICLE + "NUM_PARUTION"),
        "num_sequence": text(_CHRONICLE + "NUM_SEQUENCE"),
        "origine_publi": text(_CHRONICLE + "ORIGINE_PUBLI"),
    }
    return {"texte": texte, "sommaire": _structure(root.find("STRUCT")), "versions": _versions_legi(root, "LIEN_TXT")}


def _parse_texte_version(root):
    def text(path):
        return _clean(root.findtext(path))

    texte = {
        "nature": text(_COMMUN + "NATURE"),
        "titre": text(_TEXTE_VERSION + "TITRE"),
        "titre_full": text(_TEXTE_VERSION + "TITREFULL"),
        "autorite": text(_TEXTE_VERSION + "AUTORITE"),
        "ministere": text(_TEXTE_VERSION + "MINISTERE"),
        "id_eli": text(_COMMUN + "ID_ELI"),
        "mcs_txt": _all_text(root.find(_TEXTE_VERSION + "MCS_TXT")),
        **{block.lower(): _html(root.find(f"{block}/CONTENU")) for block in _HTML_BLOCKS},
    }
    liens = [
        (_clean(el.get("typelien")), _clean(el.get("sens")), _clean(el.get("cidtexte")), _clean(el.get("id")),
         _clean(el.get("nortexte")), _clean(el.get("num")), _clean(el.get("numtexte")),
         _date(el.get("datesignatexte")), _clean(el.get("naturetexte")), _clean("".join(el.itertext())))
        for el in root.iterfind(_TEXTE_VERSION + "LIENS/LIEN")
    ]
    return {"texte": texte, "liens": liens}


def _parent_cid(root):
    """Identifier of the parent text (`CONTEXTE/TEXTE/@cid`): the archive is flat, the path does not give it."""
    contexte = root.find("CONTEXTE/TEXTE")
    return _clean(contexte.get("cid")) if contexte is not None else None


def _all_text(element):
    return _clean(" ".join(element.itertext())) if element is not None else None


def _parse_article(root):
    meta = "META/META_SPEC/META_ARTICLE/"
    row = (
        _parent_cid(root),
        _clean(root.findtext(meta + "NUM")),
        _clean(root.findtext(meta + "TYPE")),
        _clean(root.findtext(_COMMUN + "ID_ELI")),
        _html(root.find("BLOC_TEXTUEL/CONTENU")),
    )
    return {"row": row, "versions": _versions_legi(root, "LIEN_ART")}


def _parse_section(root):
    row = (
        _parent_cid(root),
        _clean(root.findtext("TITRE_TA")),
        _clean(root.findtext("COMMENTAIRE")),
    )
    return {"row": row, "sommaire": _structure(root.find("STRUCTURE_TA"))}


def _parse_jo(root):
    meta = "META/META_SPEC/META_CONTENEUR/"
    row = (
        _clean(root.findtext(meta + "TITRE")),
        _clean(root.findtext(meta + "NUM")),
        _date(root.findtext(meta + "DATE_PUBLI")),
        _clean(root.findtext(_COMMUN + "ID_ELI")),
    )
    rows = []

    def walk(element, parent_position):
        for child in element:
            if child.tag == "TM":
                position = len(rows)
                rows.append((position, parent_position, _int(child.get("niv")), _clean(child.findtext("TITRE_TM")),
                             None))
                walk(child, position)
            elif child.tag == "LIEN_TXT":
                rows.append((len(rows), parent_position, None, _clean(child.get("titretxt")),
                             _clean(child.get("idtxt"))))

    structure = root.find("STRUCTURE_TXT")
    if structure is not None:
        walk(structure, None)
    return {"row": row, "sommaire": rows}


_PARSERS = {
    "TEXTELR": _parse_textelr,
    "TEXTE_VERSION": _parse_texte_version,
    "ARTICLE": _parse_article,
    "SECTION_TA": _parse_section,
    "JO": _parse_jo,
}


def _inner_html(element):
    """Markup inside `element`, as in the XML file; None if the element is absent or empty."""
    if element is None:
        return None
    parts = [html.escape(element.text or "", quote=False)]
    parts += (etree.tostring(child, encoding="unicode", with_tail=True) for child in element)
    content = "".join(parts)
    return content if content.strip() else None


def _html(element):
    """Inner HTML of `element` with cp1252 punctuation and escaped line breaks repaired."""
    content = fix_double_escaped_entities(fix_cp1252(_inner_html(element)))
    return _ESCAPED_BR_RE.sub("<br/>", content) if content else content
