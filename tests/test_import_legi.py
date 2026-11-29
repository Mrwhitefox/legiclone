import re
import shutil
import sqlite3

import pytest

from legiclone.importers.legi import LEGI_INDEXES, LegiImportError, check_schema, import_legi

CODE_CIVIL = "LEGITEXT000006070721"
ART_1240 = "LEGIARTI000032041571"


def test_delta_applied_after_global(legi_import):
    corpus = legi_import[2]
    assert corpus.fonds == "LEGI"
    assert corpus.last_update == "20261116-104909"
    assert corpus.corpus_date == "2026-11-16"


def test_sample_content_imported(legi_db):
    count = lambda sql: legi_db.execute(sql).fetchone()[0]
    assert count(f"SELECT count(*) FROM articles WHERE cid = '{CODE_CIVIL}' AND num = '1242'") == 3
    assert count("SELECT count(*) FROM sections") >= 7
    assert count(f"SELECT count(*) FROM sommaires WHERE cid = '{CODE_CIVIL}'") > 0
    assert count("SELECT count(*) FROM liens") > 0
    assert count("SELECT count(*) FROM textes_versions WHERE cid = 'JORFTEXT000000874448'") == 2


def test_lc_indexes_present(legi_db):
    names = {r[0] for r in legi_db.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert set(LEGI_INDEXES) <= names


D = "'2020-01-01'"


@pytest.mark.parametrize(
    "index, sql",
    [
        ("lc_articles_cid_num",
         (f"SELECT id FROM articles WHERE cid = 'X' AND num = '1' AND date_debut <= {D} AND date_fin > {D}"
          " ORDER BY date_debut DESC LIMIT 1")),
        ("lc_articles_section", "SELECT id FROM articles WHERE section = 'X'"),
        ("lc_sommaires_parent",
         (f"SELECT s.element FROM sommaires s LEFT JOIN sections sec ON sec.id = s.element"
          f" WHERE s.cid = 'X' AND s.parent = 'Y' AND s.debut <= {D} AND s.fin > {D} ORDER BY s.position")),
        ("lc_sommaires_root",
         (f"SELECT s.element FROM sommaires s LEFT JOIN sections sec ON sec.id = s.element"
          f" WHERE s.cid = 'X' AND s.parent IS NULL AND s._source = 'struct/X' AND s.debut <= {D} AND s.fin > {D}"
          " ORDER BY s.position")),
        ("lc_liens_dst", "SELECT src_id FROM liens WHERE dst_id = 'X' AND NOT _reversed"),
        ("lc_liens_src_reversed", "SELECT dst_id FROM liens WHERE src_id = 'X' AND _reversed"),
        ("lc_textes_versions_cid",
         (f"SELECT id FROM textes_versions WHERE cid = 'X' AND date_debut <= {D} AND date_fin > {D}"
          " ORDER BY date_debut DESC LIMIT 1")),
        ("lc_sommaires_element",
         (f"SELECT s.cid FROM sommaires s LEFT JOIN sections sec ON sec.id = s.element"
          f" WHERE s.element = 'X' AND s.debut <= {D} AND s.fin > {D} ORDER BY s.debut DESC LIMIT 1")),
        ("lc_textes_versions_codes", "SELECT id FROM textes_versions WHERE nature = 'CODE' ORDER BY titre"),
    ],
)
def test_queries_use_their_index(legi_db, index, sql):
    """Each `lc_*` index serves the matching query of `legiclone.store.legi` (ADR 0006)."""
    plan = " ".join(r[3] for r in legi_db.execute("EXPLAIN QUERY PLAN " + sql))
    assert re.search(rf"USING (COVERING )?INDEX {index}\b", plan), plan
    rest = plan.replace("SCAN CONSTANT ROW", "")
    if " WHERE " in LEGI_INDEXES[index]:
        # Scanning a partial index only reads its own rows (e.g. the ~100 codes): allowed.
        rest = re.sub(rf"SCAN \w+ USING (COVERING )?INDEX {index}\b", "", rest)
    assert "SCAN" not in rest, plan


def _search(fts_db, query):
    return [r[0] for r in fts_db.execute("SELECT id FROM articles_fts WHERE articles_fts MATCH ? ORDER BY rank", (query,))]


def test_fts_finds_article_1240(fts_db):
    assert ART_1240 in _search(fts_db, '"dommage" "autrui"')


def test_fts_ignores_accents(fts_db):
    assert _search(fts_db, "responsabilite") == _search(fts_db, "responsabilité")
    assert _search(fts_db, "responsabilite")


def test_fts_text_is_clean(fts_db):
    texte = fts_db.execute("SELECT texte FROM articles_fts WHERE id = ?", (ART_1240,)).fetchone()[0]
    assert texte.startswith("Tout fait quelconque de l'homme")
    assert "<" not in texte


def test_fts_titles_indexed(fts_db):
    ids = [r[0] for r in fts_db.execute("SELECT id FROM textes_fts WHERE textes_fts MATCH 'civil'")]
    assert CODE_CIVIL in ids


def test_fts_meta_matches_corpus(legi_import, fts_db):
    meta = dict(fts_db.execute("SELECT key, value FROM meta"))
    assert meta["fonds"] == "LEGI"
    assert meta["last_update"] == legi_import[2].last_update


def test_no_temporary_file_left(legi_import):
    fts_path = legi_import[1]
    assert not fts_path.with_name(fts_path.name + ".tmp").exists()


def test_reimport_is_idempotent(legi_import, legi_tarballs, tmp_path):
    db_path, fts_path = tmp_path / "legi.sqlite", tmp_path / "legi-fts.sqlite"
    shutil.copy(legi_import[0], db_path)
    corpus = import_legi(db_path, legi_tarballs, fts_path, quiet=True)
    assert corpus == legi_import[2]
    assert fts_path.exists()


def test_unknown_schema_rejected(legi_import, tmp_path):
    db_path = tmp_path / "legi.sqlite"
    shutil.copy(legi_import[0], db_path)
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE db_meta SET value = 7 WHERE key = 'schema_version'")
    with pytest.raises(LegiImportError, match="Schéma legi.py inattendu"):
        check_schema(conn)
    conn.close()
