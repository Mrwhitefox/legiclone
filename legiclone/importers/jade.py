"""JADE import: decisions of the administrative courts (Conseil d'État, CAA, TA, Tribunal des conflits)
into `jade.sqlite` (ADR 0005).

Reads the DILA `.tar.gz` archives without extracting them (libarchive), one XML file per decision.
The most recent global archive rebuilds the database (into a temporary file, swapped in atomically);
the deltas published after it are then applied in date order, one transaction each. An archive already
applied is skipped, so running the import twice changes nothing. After each import, the `lc_*` indexes
are refreshed and the full-text index is rebuilt into `jade-fts.sqlite` (ADR 0006).
Schema: `docs/data-model.md`, JADE (J1–J5).
"""

import html
import os
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import libarchive
from lxml import etree

from legiclone.models import CorpusInfo
from legiclone.text import fix_cp1252, fix_double_escaped_entities, html_to_text

FONDS = "JADE"
SCHEMA_VERSION = 1
FTS_SCHEMA_VERSION = 1

# B-tree indexes (ADR 0006). Each one is checked by a query-plan test.
JADE_INDEXES = {
    "lc_decisions_date": "CREATE INDEX IF NOT EXISTS lc_decisions_date ON decisions (date_dec)",
    "lc_decisions_degre_date": "CREATE INDEX IF NOT EXISTS lc_decisions_degre_date ON decisions (degre, date_dec)",
    "lc_decisions_juridiction_date": (
        "CREATE INDEX IF NOT EXISTS lc_decisions_juridiction_date ON decisions (juridiction, date_dec)"
    ),
    "lc_decisions_numero": "CREATE INDEX IF NOT EXISTS lc_decisions_numero ON decisions (numero)",
    "lc_decisions_ecli": "CREATE INDEX IF NOT EXISTS lc_decisions_ecli ON decisions (ecli)",
    "lc_requetes_numero": "CREATE INDEX IF NOT EXISTS lc_requetes_numero ON requetes (numero)",
}

_FTS_SCHEMA = """
CREATE VIRTUAL TABLE decisions_fts USING fts5(
    titre, sommaire, texte,
    id UNINDEXED, numero UNINDEXED, degre UNINDEXED, date_dec UNINDEXED, solution UNINDEXED,
    juridiction UNINDEXED, formation UNINDEXED,
    tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
_FTS_COLUMNS = ("titre", "sommaire", "texte", "id", "numero", "degre", "date_dec", "solution",
                "juridiction", "formation")
# Sommaire entries (SCT then ANA, as in the XML) joined in order (the subquery walks the (decision_id, rang) key).
_FTS_SOURCE = """
SELECT d.id, d.numero, d.degre, d.date_dec, d.solution, d.juridiction, d.formation, d.titre,
       d.contenu, d.citation_jp,
       (SELECT group_concat(texte, char(10)) FROM
           (SELECT texte FROM sommaires s WHERE s.decision_id = d.id ORDER BY rang))
FROM decisions d
"""

GLOBAL_RE = re.compile(r"jade_global_(\d{8}-\d{6})\.tar\.gz$", re.IGNORECASE)
DELTA_RE = re.compile(r"^JADE_(\d{8}-\d{6})\.tar\.gz$", re.IGNORECASE)
_ID_RE = re.compile(r"CETATEXT\d+")
# A few HTML fields carry a double-escaped line break (`&lt;br/&gt;` in the XML), shown as text otherwise.
_ESCAPED_BR_RE = re.compile(r"&lt;br\s*/?&gt;", re.IGNORECASE)
# NUMERO may hold several application numbers: "89NT00873 89NT00876", "63099 ! 58711".
_NUMERO_SEP_RE = re.compile(r"[\s!,;]+")
# Placeholder DILA uses for an unknown decision date.
_PLACEHOLDER_DATE = "2999-01-01"

_SCHEMA = """
CREATE TABLE decisions (
    id                TEXT PRIMARY KEY,
    juridiction       TEXT,
    juridiction_brute TEXT,
    degre             TEXT,
    formation         TEXT,
    numero            TEXT,
    date_dec          TEXT,
    titre             TEXT,
    solution          TEXT,
    type_rec          TEXT,
    publie            INTEGER NOT NULL,
    publi_recueil     TEXT,
    ecli              TEXT,
    president         TEXT,
    rapporteur        TEXT,
    commissaire_gvt   TEXT,
    avocats           TEXT,
    contenu           TEXT,
    citation_jp       TEXT,
    _archive          TEXT NOT NULL,
    _mtime            INTEGER NOT NULL
);
CREATE TABLE requetes (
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
    "id", "juridiction", "juridiction_brute", "degre", "formation", "numero", "date_dec", "titre", "solution",
    "type_rec", "publie", "publi_recueil", "ecli", "president", "rapporteur", "commissaire_gvt", "avocats",
    "contenu", "citation_jp", "_archive", "_mtime",
)
_UPSERT = (
    f"INSERT OR REPLACE INTO decisions ({', '.join(_COLUMNS)}) "
    f"VALUES ({', '.join('?' for _ in _COLUMNS)})"
)
_CHILD_TABLES = ("requetes", "sommaires", "liens")
# No DTD, no entity expansion, no network: the archives are untrusted input.
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=True)

_JURI = "META/META_SPEC/META_JURI/"
_ADMIN = "META/META_SPEC/META_JURI_ADMIN/"

# Court names, compared upper-case without accents: (pattern, display prefix, degree).
_JURIDICTIONS = (
    (re.compile(r"CONSEIL D'ETAT"), "Conseil d'État", "CE"),
    (re.compile(r"TRIBUNAL DES CONFLITS"), "Tribunal des conflits", "TC"),
    (re.compile(r"(?:COUR ADMINISTRATIVE D'APPEL|CAA)(?: DE (?P<ville>.+))?"),
     "Cour administrative d'appel", "CAA"),
    (re.compile(r"(?:TRIBUNAL ADMINISTRATIF|TA)(?: DE (?P<ville>.+))?"), "Tribunal administratif", "TA"),
)
_PARTICLES = {"DE", "DU", "DES", "LA", "LE", "LES", "EN", "SUR", "ET", "SOUS", "AUX", "L", "D"}


class JadeImportError(Exception):
    """The JADE import failed or produced a database LegiClone cannot serve."""


def normalize_juridiction(raw):
    """(display name, degree) of a JURIDICTION value; (raw, None) if the court is not recognised."""
    if raw is None:
        return None, None
    src = re.sub(r"\s+", " ", raw.replace("’", "'")).strip()
    key = unicodedata.normalize("NFKD", src).encode("ascii", "ignore").decode().upper()
    for pattern, name, degre in _JURIDICTIONS:
        if m := pattern.fullmatch(key):
            ville = m.groupdict().get("ville")
            if ville:
                # Title-case from the original (accented) spelling when it has the same length.
                ville = _title_case(src[-len(ville):] if len(src) == len(key) else ville)
                return f"{name} de {ville}", degre
            return name, degre
    return raw, None


def _title_case(name):
    """"FORT-DE-FRANCE" → "Fort-de-France", "LA REUNION" → "La Reunion", "L'HAY" → "L'Hay"."""
    out, first = [], True
    for token in re.split(r"([ \-'])", name):
        if not token or token in " -'":
            out.append(token)
            continue
        word = token.upper()
        out.append(word.lower() if word in _PARTICLES and not first else word.capitalize())
        first = False
    return "".join(out)


def download_jade(tarballs_dir):
    """Download the missing JADE archives from the DILA server (connected side only, `sync`)."""
    from legiclone.importers.legi import download_dila

    if code := download_dila(tarballs_dir, "/JADE"):
        raise JadeImportError(f"Téléchargement des archives JADE impossible (code {code}).")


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
    """Return the corpus info of a JADE database, or raise JadeImportError."""
    try:
        meta = dict(conn.execute("SELECT key, value FROM meta"))
    except sqlite3.DatabaseError as e:
        raise JadeImportError(f"Base JADE illisible : {e}") from e
    if meta.get("fonds") != FONDS:
        raise JadeImportError(f"Ce n'est pas une base JADE (fonds {meta.get('fonds')!r}).")
    if meta.get("schema_version") != str(SCHEMA_VERSION):
        raise JadeImportError(
            f"Schéma JADE inattendu : version {meta.get('schema_version')!r}, attendue {SCHEMA_VERSION}."
        )
    if not meta.get("last_update"):
        raise JadeImportError("Base JADE sans date de corpus (meta.last_update vide).")
    return CorpusInfo(fonds=FONDS, last_update=meta["last_update"], schema_version=SCHEMA_VERSION)


def import_jade(db_path, tarballs_dir, fts_path):
    """Bring `db_path` up to date with the archives of `tarballs_dir`, then its indexes and full-text index.

    Returns the corpus info. When there is nothing new to apply, neither file is modified.
    """
    db_path = str(db_path)
    latest_global, deltas = find_archives(tarballs_dir)
    current = _current_update(db_path)

    if latest_global and (current is None or latest_global[0] > current):
        _rebuild(db_path, latest_global, deltas)
    elif current is None:
        raise JadeImportError(f"Aucune archive globale JADE (*jade_global_*.tar.gz) dans {tarballs_dir}.")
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
    for sql in JADE_INDEXES.values():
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
                 id_, numero, degre, date_dec, solution, juridiction, formation)
                for id_, numero, degre, date_dec, solution, juridiction, formation, titre,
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
    return set(JADE_INDEXES) - names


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
    row, requetes, sommaires, liens = parsed
    id_ = row[0]
    _delete_decision(conn, id_)
    conn.execute(_UPSERT, row)
    conn.executemany("INSERT INTO requetes (decision_id, numero) VALUES (?, ?)",
                     ((id_, n) for n in requetes))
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


def split_numero(numero):
    """Application numbers of a NUMERO value: tokens containing a digit, in order, without duplicates."""
    if not numero:
        return []
    return list(dict.fromkeys(t for t in _NUMERO_SEP_RE.split(numero) if any(c.isdigit() for c in t)))


def _parse_decision(data, name, archive_name, mtime):
    """(decisions row, application numbers, sommaire entries, links) of one XML file."""
    try:
        root = etree.fromstring(data, _PARSER)
    except etree.XMLSyntaxError as e:
        raise JadeImportError(f"{archive_name} : XML illisible ({name}) : {e}") from e
    if root.tag != "TEXTE_JURI_ADMIN":
        raise JadeImportError(f"{archive_name} : racine inattendue {root.tag!r} ({name}).")

    def text(path):
        return _clean(root.findtext(path))

    id_ = text("META/META_COMMUN/ID")
    if not id_:
        raise JadeImportError(f"{archive_name} : ID manquant ({name}).")
    date_dec = text(_JURI + "DATE_DEC")
    if date_dec == _PLACEHOLDER_DATE:
        date_dec = None
    juridiction_brute = text(_JURI + "JURIDICTION")
    juridiction, degre = normalize_juridiction(juridiction_brute)
    numero = text(_JURI + "NUMERO")

    row = (
        id_, juridiction, juridiction_brute, degre, text(_ADMIN + "FORMATION"), numero, date_dec,
        text(_JURI + "TITRE"), text(_JURI + "SOLUTION"), text(_ADMIN + "TYPE_REC"),
        int("/publie/" in f"/{name}"), text(_ADMIN + "PUBLI_RECUEIL"), text(_ADMIN + "ECLI"),
        text(_ADMIN + "PRESIDENT"), text(_ADMIN + "RAPPORTEUR"), text(_ADMIN + "COMMISSAIRE_GVT"),
        text(_ADMIN + "AVOCATS"),
        _html(root.find("TEXTE/BLOC_TEXTUEL/CONTENU")),
        _html(root.find("TEXTE/CITATION_JP/CONTENU")),
        archive_name, mtime,
    )
    sommaires = []
    for el in root.iterfind("TEXTE/SOMMAIRE/*"):
        if el.tag in ("SCT", "ANA") and (texte := _clean("".join(el.itertext()))):
            sommaires.append((el.tag, _clean(el.get("TYPE")), _clean(el.get("ID")), texte))
    liens = [
        (_clean(el.get("typelien")) or "", _clean(el.get("id")), _clean(el.get("datesignatexte")),
         _clean("".join(el.itertext())))
        for el in root.iterfind("LIENS/LIEN")
    ]
    return row, split_numero(numero), sommaires, liens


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
