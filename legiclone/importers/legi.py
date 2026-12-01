"""LEGI import: legi.py wrapper, schema check, LegiClone indexes and full-text index.

This is the only module that runs legi.py (ADR 0004). After each import it creates the
`lc_*` indexes and rebuilds the FTS5 index into a separate file, swapped in atomically (ADR 0006).
"""

import os
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime

from legiclone.models import CorpusInfo
from legiclone.text import html_to_text

FONDS = "LEGI"
EXPECTED_SCHEMA_VERSION = 6
FTS_SCHEMA_VERSION = 2  # 2: nature of the text in articles_fts, date_texte in textes_fts (ADR 0012)
_SENTINEL = "2999-01-01"  # legi.py: unknown or open-ended date

# B-tree indexes missing from legi.py's schema (ADR 0006). Each one is checked by a query-plan test.
LEGI_INDEXES = {
    "lc_articles_cid_num": "CREATE INDEX IF NOT EXISTS lc_articles_cid_num ON articles (cid, num, date_debut)",
    "lc_articles_section": "CREATE INDEX IF NOT EXISTS lc_articles_section ON articles (section)",
    "lc_sommaires_parent": "CREATE INDEX IF NOT EXISTS lc_sommaires_parent ON sommaires (parent, debut)",
    "lc_sommaires_root": "CREATE INDEX IF NOT EXISTS lc_sommaires_root ON sommaires (cid, debut) WHERE parent IS NULL",
    "lc_liens_dst": "CREATE INDEX IF NOT EXISTS lc_liens_dst ON liens (dst_id) WHERE NOT _reversed",
    "lc_liens_src_reversed": "CREATE INDEX IF NOT EXISTS lc_liens_src_reversed ON liens (src_id) WHERE _reversed",
    "lc_textes_versions_cid": "CREATE INDEX IF NOT EXISTS lc_textes_versions_cid ON textes_versions (cid, date_debut)",
    "lc_sommaires_element": "CREATE INDEX IF NOT EXISTS lc_sommaires_element ON sommaires (element, debut)",
    "lc_textes_versions_codes": (
        "CREATE INDEX IF NOT EXISTS lc_textes_versions_codes ON textes_versions (titre) WHERE nature = 'CODE'"
    ),
}

_FTS_TOKENIZER = "unicode61 remove_diacritics 2"
_FTS_SCHEMA = f"""
CREATE VIRTUAL TABLE articles_fts USING fts5(
    texte, id UNINDEXED, cid UNINDEXED, num UNINDEXED, etat UNINDEXED,
    date_debut UNINDEXED, date_fin UNINDEXED, nature UNINDEXED,
    tokenize = '{_FTS_TOKENIZER}'
);
CREATE VIRTUAL TABLE textes_fts USING fts5(
    titre, id UNINDEXED, cid UNINDEXED, nature UNINDEXED, etat UNINDEXED,
    date_debut UNINDEXED, date_fin UNINDEXED, date_texte UNINDEXED,
    tokenize = '{_FTS_TOKENIZER}'
);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
_BATCH_SIZE = 5000


class LegiImportError(Exception):
    """The LEGI import failed or produced a database LegiClone cannot serve."""


def run_legi_py(db_path, tarballs_dir, quiet=False):
    """Run `legi.tar2sqlite` on the archives of `tarballs_dir`, in a subprocess."""
    cmd = [sys.executable, "-m", "legi.tar2sqlite", str(db_path), str(tarballs_dir)]
    result = subprocess.run(cmd, capture_output=quiet, text=True, check=False)
    if result.returncode != 0:
        detail = (result.stderr or "")[-2000:] if quiet else ""
        raise LegiImportError(f"legi.py a échoué (code {result.returncode}). {detail}".strip())


# `legi.download` reads its DILA directory (`DILA_LEGI_DIR`) when called: other fonds reuse it.
_DOWNLOAD = "import sys, legi.download as d; d.DILA_LEGI_DIR = sys.argv[2]; d.download_legi(sys.argv[1])"


def download_dila(tarballs_dir, dila_dir):
    """Download the archives of `dila_dir` (`/LEGI`, `/CONSTIT`…) missing from `tarballs_dir`, with legi.py's
    downloader (resumes `.part` files). Connected side only (`sync`). Returns the process exit code."""
    os.makedirs(tarballs_dir, exist_ok=True)
    return subprocess.run([sys.executable, "-c", _DOWNLOAD, str(tarballs_dir), dila_dir], check=False).returncode


def download_legi(tarballs_dir):
    """Download the missing LEGI archives from the DILA server (connected side only, `sync`)."""
    if code := download_dila(tarballs_dir, "/LEGI"):
        raise LegiImportError(f"Téléchargement des archives LEGI impossible (code {code}).")


def check_schema(conn):
    """Check that the database is one LegiClone knows how to serve, and return its corpus info."""
    try:
        meta = dict(conn.execute("SELECT key, value FROM db_meta"))
    except sqlite3.DatabaseError as e:
        raise LegiImportError(f"Base LEGI illisible : {e}") from e
    version = meta.get("schema_version")
    if version != EXPECTED_SCHEMA_VERSION:
        raise LegiImportError(
            f"Schéma legi.py inattendu : version {version!r}, attendue {EXPECTED_SCHEMA_VERSION}."
        )
    if meta.get("raw") != 0:
        raise LegiImportError("Base LEGI en mode brut (raw) : seules les données normalisées sont prises en charge.")
    last_update = meta.get("last_update")
    if not last_update:
        raise LegiImportError("Base LEGI sans date de corpus (db_meta.last_update vide).")
    return CorpusInfo(fonds=FONDS, last_update=last_update, schema_version=version)


def create_indexes(conn):
    """Create the `lc_*` indexes (idempotent) and refresh the planner statistics."""
    for sql in LEGI_INDEXES.values():
        conn.execute(sql)
    conn.execute("ANALYZE")
    conn.commit()


def build_fts(db_path, fts_path, corpus):
    """Rebuild the full-text index from scratch into `fts_path`, atomically."""
    tmp_path = f"{fts_path}.tmp"
    if os.path.exists(tmp_path):
        os.remove(tmp_path)
    src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    dst = sqlite3.connect(tmp_path)
    try:
        dst.executescript(_FTS_SCHEMA)
        # Nature of each text (`cid`), from its latest version: the articles are filtered by it.
        natures = dict(src.execute("SELECT cid, nature FROM textes_versions ORDER BY cid, date_debut"))
        _insert_batches(
            dst,
            "INSERT INTO articles_fts (texte, id, cid, num, etat, date_debut, date_fin, nature)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                (_article_text(bloc, nota), id_, cid, num, etat, debut, fin, natures.get(cid))
                for id_, cid, num, etat, debut, fin, bloc, nota in src.execute(
                    "SELECT id, cid, num, etat, date_debut, date_fin, bloc_textuel, nota FROM articles"
                )
            ),
        )
        _insert_batches(
            dst,
            "INSERT INTO textes_fts (titre, id, cid, nature, etat, date_debut, date_fin, date_texte)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            src.execute(
                "SELECT COALESCE(NULLIF(titrefull, ''), titre, ''), id, cid, nature, etat, date_debut, date_fin,"
                f"  NULLIF(NULLIF(date_texte, ''), '{_SENTINEL}')"
                "  FROM textes_versions"
            ),
        )
        dst.executemany(
            "INSERT INTO meta (key, value) VALUES (?, ?)",
            [
                ("fonds", corpus.fonds),
                ("last_update", corpus.last_update),
                ("fts_schema_version", str(FTS_SCHEMA_VERSION)),
                ("built_at", datetime.now(UTC).isoformat(timespec="seconds")),
            ],
        )
        dst.execute("INSERT INTO articles_fts (articles_fts) VALUES ('optimize')")
        dst.execute("INSERT INTO textes_fts (textes_fts) VALUES ('optimize')")
        dst.commit()
    except BaseException:
        dst.close()
        os.remove(tmp_path)
        raise
    finally:
        src.close()
    dst.close()
    os.replace(tmp_path, fts_path)


def import_legi(db_path, tarballs_dir, fts_path, quiet=False):
    """Full LEGI import: legi.py, schema check, indexes, full-text index. Returns the corpus info."""
    run_legi_py(db_path, tarballs_dir, quiet=quiet)
    conn = sqlite3.connect(db_path)
    try:
        corpus = check_schema(conn)
        create_indexes(conn)
    finally:
        conn.close()
    build_fts(db_path, fts_path, corpus)
    return corpus


def _article_text(bloc_textuel, nota):
    text = html_to_text(bloc_textuel)
    nota_text = html_to_text(nota)
    return f"{text}\n{nota_text}" if nota_text else text


def _insert_batches(conn, sql, rows):
    batch = []
    for row in rows:
        batch.append(row)
        if len(batch) >= _BATCH_SIZE:
            conn.executemany(sql, batch)
            batch.clear()
    if batch:
        conn.executemany(sql, batch)
