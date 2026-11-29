import re
import shutil
import sqlite3

import libarchive
import pytest

from conftest import CONSTIT_DELTA_ARCHIVE, CONSTIT_GLOBAL_ARCHIVE, FIXTURES
from legiclone.importers.constit import CONSTIT_INDEXES, ConstitImportError, import_constit
from legiclone.text import html_to_text

DC_71_44 = "CONSTEXT000017665605"
FNR_59_1 = "CONSTEXT000017665082"
ORGA_81_31 = "CONSTEXT000017667336"
AN_93_1615 = "CONSTEXT000017667265"
DELTA_QPC = "CONSTEXT000055127817"


def run(db_path, tarballs_dir):
    return import_constit(db_path, tarballs_dir, db_path.with_name("constit-fts.sqlite"))


def count(conn, where="1"):
    return conn.execute(f"SELECT count(*) FROM decisions WHERE {where}").fetchone()[0]


def tarballs(tmp_path, *names):
    d = tmp_path / "tarballs"
    d.mkdir(exist_ok=True)
    for name in names:
        shutil.copy(FIXTURES / name, d / name)
    return d


def fixture_member(decision_id):
    """(path, bytes) of a decision file in the sample global archive."""
    with libarchive.file_reader(str(FIXTURES / CONSTIT_GLOBAL_ARCHIVE)) as reader:
        for entry in reader:
            if entry.pathname.endswith(f"/{decision_id}.xml"):
                return entry.pathname, b"".join(entry.get_blocks())
    raise LookupError(decision_id)


def write_delta(path, files):
    """Synthetic delta archive: {member path: bytes}, under a dated root folder as DILA does."""
    root = path.name.removeprefix("CONSTIT_").removesuffix(".tar.gz")
    with libarchive.file_writer(str(path), "ustar", "gzip") as writer:
        for name, data in files.items():
            writer.add_file_from_memory(f"{root}/{name}", len(data), data, permission=0o644)


# Import of the fixtures

def test_global_then_delta(constit_import, constit_db):
    corpus = constit_import[2]
    assert (corpus.fonds, corpus.last_update, corpus.corpus_date) == ("CONSTIT", "20261123-213608", "2026-11-23")
    assert count(constit_db) == 15 + 6
    assert count(constit_db, f"id = '{DELTA_QPC}'") == 1
    archives = [r[0] for r in constit_db.execute("SELECT name FROM archives ORDER BY name")]
    assert archives == [CONSTIT_DELTA_ARCHIVE, CONSTIT_GLOBAL_ARCHIVE]


def test_decision_fields(constit_db):
    d = constit_db.execute("SELECT * FROM decisions WHERE id = ?", (DC_71_44,)).fetchone()
    assert (d["numero"], d["nature"], d["date_dec"]) == ("71-44", "DC", "1971-07-16")
    assert d["solution"] == "Non conformité partielle"
    assert d["juridiction"] == "Conseil constitutionnel"
    assert d["ecli"].startswith("ECLI:FR:CC:1971:")
    assert (d["loi_def_num"], d["loi_def_date"]) == ("71-604", "1971-07-20")
    assert d["saisines"]  # one of the few decisions with a SAISINES block
    assert d["_archive"] == CONSTIT_GLOBAL_ARCHIVE and d["_mtime"] > 0


def test_empty_values_are_null(constit_db):
    orga = constit_db.execute("SELECT * FROM decisions WHERE id = ?", (ORGA_81_31,)).fetchone()
    assert orga["solution"] is None
    an = constit_db.execute("SELECT * FROM decisions WHERE id = ?", (AN_93_1615,)).fetchone()
    # LOI_DEF date="2999-01-01" nor="SUPPRIME" num="": no referred law
    assert (an["loi_def_num"], an["loi_def_date"], an["loi_def_nor"]) == (None, None, None)
    assert an["observations"] is None
    assert count(constit_db, "titre != trim(titre) OR titre = ''") == 0
    assert count(constit_db, "nor = '' OR ancien_id = '' OR titre_jo = ''") == 0


def test_contenu_is_html_kept_as_published(constit_db):
    contenu = constit_db.execute("SELECT contenu FROM decisions WHERE id = ?", (DC_71_44,)).fetchone()[0]
    assert "<br/>" in contenu
    text = html_to_text(contenu)
    assert "<br" not in text and "association" in text.lower()


def test_numero_is_not_unique(constit_db):
    assert count(constit_db, "numero = '61-1'") == 2  # AUTR and AR16
    assert count(constit_db, "numero = '2022-5813 AN /' AND nature = 'QPC'") == 2  # two distinct files


# Updates

def test_idempotent(constit_import, tmp_path):
    d = tarballs(tmp_path, CONSTIT_GLOBAL_ARCHIVE, CONSTIT_DELTA_ARCHIVE)
    db_path = tmp_path / "constit.sqlite"
    run(db_path, d)
    fts_path = db_path.with_name("constit-fts.sqlite")
    before = db_path.read_bytes(), fts_path.read_bytes()
    corpus = run(db_path, d)
    assert corpus.last_update == "20261123-213608"
    assert (db_path.read_bytes(), fts_path.read_bytes()) == before


def test_delta_applied_on_existing_base(tmp_path):
    d = tarballs(tmp_path, CONSTIT_GLOBAL_ARCHIVE)
    db_path = tmp_path / "constit.sqlite"
    assert run(db_path, d).last_update == "20261108-140000"
    shutil.copy(FIXTURES / CONSTIT_DELTA_ARCHIVE, d / CONSTIT_DELTA_ARCHIVE)
    assert run(db_path, d).last_update == "20261123-213608"
    conn = sqlite3.connect(db_path)
    assert count(conn) == 21
    conn.close()


def test_delta_replaces_and_deletes(tmp_path):
    d = tarballs(tmp_path, CONSTIT_GLOBAL_ARCHIVE, CONSTIT_DELTA_ARCHIVE)
    path, data = fixture_member(DC_71_44)
    assert b"Non conformit\xc3\xa9 partielle" in data
    changed = data.replace(b"Non conformit\xc3\xa9 partielle", b"Solution corrig\xc3\xa9e")
    fnr_path, _ = fixture_member(FNR_59_1)
    deletions = f"{fnr_path.removesuffix('.xml')}\n".encode()
    write_delta(d / "CONSTIT_20261130-120000.tar.gz",
                {path: changed, "liste_suppression_constit.dat": deletions})

    db_path = tmp_path / "constit.sqlite"
    assert run(db_path, d).last_update == "20261130-120000"
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT solution, _archive FROM decisions WHERE id = ?", (DC_71_44,)).fetchone() == (
        "Solution corrigée", "CONSTIT_20261130-120000.tar.gz")
    assert count(conn, f"id = '{FNR_59_1}'") == 0
    assert count(conn) == 21 - 1
    conn.close()


def test_delta_older_than_global_is_ignored(tmp_path):
    d = tarballs(tmp_path, CONSTIT_GLOBAL_ARCHIVE)
    fnr_path, _ = fixture_member(FNR_59_1)
    write_delta(d / "CONSTIT_20261101-000000.tar.gz",
                {"liste_suppression_constit.dat": f"{fnr_path}\n".encode()})
    db_path = tmp_path / "constit.sqlite"
    run(db_path, d)
    conn = sqlite3.connect(db_path)
    assert count(conn, f"id = '{FNR_59_1}'") == 1
    assert count(conn, "1") == 15
    conn.close()


def test_newer_global_rebuilds_base(tmp_path):
    d = tarballs(tmp_path, CONSTIT_GLOBAL_ARCHIVE, CONSTIT_DELTA_ARCHIVE)
    db_path = tmp_path / "constit.sqlite"
    run(db_path, d)
    shutil.copy(FIXTURES / CONSTIT_GLOBAL_ARCHIVE, d / "Freemium_constit_global_20261201-000000.tar.gz")
    assert run(db_path, d).last_update == "20261201-000000"
    conn = sqlite3.connect(db_path)
    assert count(conn) == 15  # the older delta is not reapplied over the newer global archive
    assert not (tmp_path / "constit.sqlite.tmp").exists()
    conn.close()


# Errors

def test_no_archive(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(ConstitImportError, match="Aucune archive globale"):
        run(tmp_path / "constit.sqlite", tmp_path / "empty")


def test_invalid_xml_leaves_base_untouched(tmp_path):
    d = tarballs(tmp_path, CONSTIT_GLOBAL_ARCHIVE)
    db_path = tmp_path / "constit.sqlite"
    run(db_path, d)
    write_delta(d / "CONSTIT_20261130-120000.tar.gz", {"constit/global/CONS/TEXT/x/CONSTEXT1.xml": b"<oops>"})
    with pytest.raises(ConstitImportError, match="XML illisible"):
        run(db_path, d)
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT value FROM meta WHERE key = 'last_update'").fetchone()[0] == "20261108-140000"
    assert count(conn, "1") == 15
    conn.close()


# Indexes and full-text index (ADR 0006)

def test_lc_indexes_present(constit_db):
    names = {r[0] for r in constit_db.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert set(CONSTIT_INDEXES) <= names


@pytest.mark.parametrize(
    "index, sql",
    [
        ("lc_decisions_numero", "SELECT id FROM decisions WHERE numero = '2010-1' AND nature = 'QPC'"),
        ("lc_decisions_numero", "SELECT id FROM decisions WHERE numero >= '2010-1 ' AND numero < '2010-1!'"),
        ("lc_decisions_date", "SELECT id FROM decisions ORDER BY date_dec DESC LIMIT 20"),
        ("lc_decisions_nature_date",
         "SELECT id FROM decisions WHERE nature = 'QPC' ORDER BY date_dec DESC LIMIT 20"),
    ],
)
def test_queries_use_their_index(constit_db, index, sql):
    plan = " ".join(r[3] for r in constit_db.execute("EXPLAIN QUERY PLAN " + sql))
    assert re.search(rf"INDEX {index}\b", plan), plan
    if " WHERE " in sql:
        assert "SCAN" not in plan, plan


@pytest.fixture
def constit_fts(constit_import):
    conn = sqlite3.connect(f"file:{constit_import[1]}?mode=ro", uri=True)
    yield conn
    conn.close()


def search(conn, query):
    return [r[0] for r in conn.execute(
        "SELECT id FROM decisions_fts WHERE decisions_fts MATCH ? ORDER BY rank", (query,))]


def test_fts_indexes_every_decision(constit_db, constit_fts):
    assert constit_fts.execute("SELECT count(*) FROM decisions_fts").fetchone()[0] == count(constit_db)


def test_fts_finds_decision(constit_fts):
    assert DC_71_44 in search(constit_fts, '"liberté d\'association"')


def test_fts_ignores_accents(constit_fts):
    assert search(constit_fts, "liberte") == search(constit_fts, "liberté") != []


def test_fts_text_is_clean(constit_fts):
    texte = constit_fts.execute("SELECT texte FROM decisions_fts WHERE id = ?", (DC_71_44,)).fetchone()[0]
    assert "<br" not in texte and "&amp;" not in texte


def test_fts_meta_matches_corpus(constit_import, constit_fts):
    meta = dict(constit_fts.execute("SELECT key, value FROM meta"))
    assert (meta["fonds"], meta["last_update"]) == ("CONSTIT", constit_import[2].last_update)
    assert not constit_import[1].with_name(constit_import[1].name + ".tmp").exists()


def test_fts_rebuilt_after_delta(tmp_path):
    d = tarballs(tmp_path, CONSTIT_GLOBAL_ARCHIVE)
    db_path = tmp_path / "constit.sqlite"
    run(db_path, d)
    shutil.copy(FIXTURES / CONSTIT_DELTA_ARCHIVE, d / CONSTIT_DELTA_ARCHIVE)
    run(db_path, d)
    conn = sqlite3.connect(db_path.with_name("constit-fts.sqlite"))
    assert conn.execute("SELECT value FROM meta WHERE key = 'last_update'").fetchone()[0] == "20261123-213608"
    assert conn.execute("SELECT count(*) FROM decisions_fts WHERE id = ?", (DELTA_QPC,)).fetchone()[0] == 1
    conn.close()


def test_missing_fts_rebuilt_without_new_archive(tmp_path):
    d = tarballs(tmp_path, CONSTIT_GLOBAL_ARCHIVE)
    db_path = tmp_path / "constit.sqlite"
    run(db_path, d)
    db_path.with_name("constit-fts.sqlite").unlink()
    run(db_path, d)
    assert db_path.with_name("constit-fts.sqlite").exists()


def test_double_escaped_entities_repaired(constit_db, constit_fts):
    # Recent DILA files contain `&amp;nbsp;`, shown literally as "&nbsp;" if kept.
    assert count(constit_db, "contenu LIKE '%&amp;nbsp;%' OR saisines LIKE '%&amp;nbsp;%'") == 0
    assert count(constit_db, "contenu LIKE '%' || char(160) || '%'") > 0
    assert constit_fts.execute("SELECT count(*) FROM decisions_fts WHERE texte LIKE '%nbsp%'").fetchone()[0] == 0
