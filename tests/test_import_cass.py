import re
import shutil
import sqlite3

import libarchive
import pytest

from conftest import CASS_DELTA_ARCHIVE, CASS_GLOBAL_ARCHIVE, FIXTURES
from legiclone.importers.cass import CASS_INDEXES, CassImportError, import_cass

CIV1 = "JURITEXT000020576274"  # 1re chambre civile, 07-21881
TC = "JURITEXT000019425557"  # Tribunal des conflits
REUNIES_1858 = "JURITEXT000006951613"  # chambres réunies, no NUMERO_AFFAIRE
NO_NATURE = "JURITEXT000007029338"
NO_CONTENU = "JURITEXT000035625020"
MIXTE_SUITE = "JURITEXT000021472282"  # SUITE_PROCEDURALE link
CRD = "JURITEXT000019936728"  # 6C-RD036, empty SOMMAIRE, &#147; &#148;
AP_18_18542 = "JURITEXT000045733406"
CRIM_21_86418 = "JURITEXT000047910857"
DELTA_ID = "JURITEXT000055143283"  # in the delta, &#133; and &#156;

TEXT_COLUMNS = {
    "decisions": ("titre", "solution", "publi_bull", "form_dec_att", "president", "avocats", "contenu", "citation_jp"),
    "sommaires": ("texte",),
    "liens": ("texte",),
}


def run(db_path, tarballs_dir):
    return import_cass(db_path, tarballs_dir, db_path.with_name("cass-fts.sqlite"))


def count(conn, table="decisions", where="1"):
    return conn.execute(f"SELECT count(*) FROM {table} WHERE {where}").fetchone()[0]


def tarballs(tmp_path, *names):
    d = tmp_path / "tarballs"
    d.mkdir(exist_ok=True)
    for name in names:
        shutil.copy(FIXTURES / name, d / name)
    return d


def fixture_member(decision_id):
    """(path, bytes) of a decision file in the sample global archive."""
    with libarchive.file_reader(str(FIXTURES / CASS_GLOBAL_ARCHIVE)) as reader:
        for entry in reader:
            if entry.pathname.endswith(f"/{decision_id}.xml"):
                return entry.pathname, b"".join(entry.get_blocks())
    raise LookupError(decision_id)


def write_delta(path, files):
    """Synthetic delta archive: {member path: bytes}, under `<date>/juri/` as DILA does."""
    root = path.name.removeprefix("CASS_").removesuffix(".tar.gz")
    with libarchive.file_writer(str(path), "ustar", "gzip") as writer:
        for name, data in files.items():
            writer.add_file_from_memory(f"{root}/juri/{name}", len(data), data, permission=0o644)


def children(conn, decision_id):
    return tuple(count(conn, t, f"decision_id = '{decision_id}'") for t in ("affaires", "sommaires", "liens"))


# Import of the fixtures

def test_global_then_delta(cass_import, cass_db):
    corpus = cass_import[2]
    assert (corpus.fonds, corpus.last_update, corpus.corpus_date) == ("CASS", "20261125-221117", "2026-11-25")
    assert count(cass_db) == 21 + 23
    assert count(cass_db, where=f"id = '{DELTA_ID}'") == 1
    archives = [r[0] for r in cass_db.execute("SELECT name FROM archives ORDER BY name")]
    assert archives == [CASS_DELTA_ARCHIVE, CASS_GLOBAL_ARCHIVE]
    meta = dict(cass_db.execute("SELECT key, value FROM meta"))
    assert meta == {"fonds": "CASS", "schema_version": "1", "last_update": "20261125-221117"}


def test_decision_fields(cass_db):
    d = cass_db.execute("SELECT * FROM decisions WHERE id = ?", (CIV1,)).fetchone()
    assert (d["juridiction"], d["formation"], d["nature"]) == ("Cour de cassation", "CHAMBRE_CIVILE_1", "ARRET")
    assert (d["numero"], d["date_dec"], d["solution"]) == ("10900487", "2009-04-30", "Rejet")
    assert d["publi_bull"] == "Bulletin 2009, I, n° 83"
    assert (d["date_dec_att"], d["president"]) == ("2007-10-22", "M. Bargue")
    assert "<br" in d["contenu"] and d["citation_jp"]
    assert d["_archive"] == CASS_GLOBAL_ARCHIVE and d["_mtime"] > 0
    assert [r[0] for r in cass_db.execute("SELECT numero FROM affaires WHERE decision_id = ?", (CIV1,))] == [
        "07-21881"]
    ap = cass_db.execute("SELECT ecli FROM decisions WHERE id = ?", (AP_18_18542,)).fetchone()[0]
    assert ap == "ECLI:FR:CCASS:2022:AP00658"


def test_empty_values_are_null(cass_db):
    tc = cass_db.execute("SELECT * FROM decisions WHERE id = ?", (TC,)).fetchone()
    assert (tc["juridiction"], tc["formation"], tc["nature"]) == ("Tribunal des conflits", None, "AUTRES_DECISIONS")
    assert cass_db.execute("SELECT nature FROM decisions WHERE id = ?", (NO_NATURE,)).fetchone()[0] is None
    no_contenu = cass_db.execute("SELECT * FROM decisions WHERE id = ?", (NO_CONTENU,)).fetchone()
    assert no_contenu["contenu"] is None and no_contenu["titre"]  # imported anyway
    assert count(cass_db, where="titre != trim(titre) OR titre = ''") == 0
    for column in ("formation", "nature", "numero", "ecli", "publi_bull", "avocats", "rapporteur", "contenu"):
        assert count(cass_db, where=f"{column} = ''") == 0, column


def test_old_decision_without_pourvoi(cass_db):
    assert cass_db.execute("SELECT date_dec FROM decisions WHERE id = ?", (REUNIES_1858,)).fetchone()[0] == (
        "1858-01-16")
    assert children(cass_db, REUNIES_1858)[0] == 0


def test_pourvoi_shared_by_several_decisions(cass_db):
    assert count(cass_db, "affaires", "numero = '18-18542'") == 2
    assert count(cass_db, "affaires", "numero = '21-86418'") == 2
    assert count(cass_db, "affaires", f"decision_id = '{CRIM_21_86418}'") == 8
    assert count(cass_db, "affaires", "numero = '6C-RD036'") == 1
    assert count(cass_db, "affaires", "numero LIKE '%.%'") == 0


def test_sommaires_in_xml_order(cass_db):
    rows = cass_db.execute(
        "SELECT rang, balise, type, sid FROM sommaires WHERE decision_id = ? ORDER BY rang", (CIV1,)).fetchall()
    assert [tuple(r) for r in rows] == [(0, "SCT", "PRINCIPAL", "1"), (1, "SCT", "REFERENCE", "1"),
                                        (2, "ANA", None, "1")]
    assert children(cass_db, CRD)[1] == 0  # empty SOMMAIRE


def test_liens(cass_db):
    rows = cass_db.execute(
        "SELECT typelien, cible_id, date FROM liens WHERE decision_id = ? ORDER BY rang", (MIXTE_SUITE,)).fetchall()
    assert tuple(rows[0]) == ("SUITE_PROCEDURALE", "JURITEXT000018641658", "2007-06-26")
    assert count(cass_db, "liens", "typelien = 'CITATION' AND cible_id IS NOT NULL") == 0


def test_cp1252_entities_repaired(cass_db):
    for table, columns in TEXT_COLUMNS.items():
        for column in columns:
            assert count(cass_db, table, f"{column} GLOB '*[\u0080-\u009f]*'") == 0, (table, column)
    crd = cass_db.execute("SELECT contenu FROM decisions WHERE id = ?", (CRD,)).fetchone()[0]
    assert "“" in crd and "”" in crd
    delta = cass_db.execute("SELECT contenu FROM decisions WHERE id = ?", (DELTA_ID,)).fetchone()[0]
    assert "…" in delta and "œ" in delta


# Updates

def test_double_escaped_br_repaired(cass_db):
    assert count(cass_db, where="contenu LIKE '%&lt;br%' OR citation_jp LIKE '%&lt;br%'") == 0
    citation = cass_db.execute("SELECT citation_jp FROM decisions WHERE id = 'JURITEXT000007046800'").fetchone()[0]
    assert citation.endswith("(rejet).<br/>")


def test_idempotent(tmp_path):
    d = tarballs(tmp_path, CASS_GLOBAL_ARCHIVE, CASS_DELTA_ARCHIVE)
    db_path = tmp_path / "cass.sqlite"
    run(db_path, d)
    fts_path = db_path.with_name("cass-fts.sqlite")
    before = db_path.read_bytes(), fts_path.read_bytes()
    assert run(db_path, d).last_update == "20261125-221117"
    assert (db_path.read_bytes(), fts_path.read_bytes()) == before


def test_delta_applied_on_existing_base(tmp_path):
    d = tarballs(tmp_path, CASS_GLOBAL_ARCHIVE)
    db_path = tmp_path / "cass.sqlite"
    assert run(db_path, d).last_update == "20261108-140000"
    shutil.copy(FIXTURES / CASS_DELTA_ARCHIVE, d / CASS_DELTA_ARCHIVE)
    assert run(db_path, d).last_update == "20261125-221117"
    conn = sqlite3.connect(db_path)
    assert count(conn) == 44
    conn.close()


def test_delta_replaces_and_deletes(tmp_path):
    d = tarballs(tmp_path, CASS_GLOBAL_ARCHIVE)
    path, data = fixture_member(CIV1)
    assert b"<SOLUTION>Rejet</SOLUTION>" in data
    changed = data.replace(b"<SOLUTION>Rejet</SOLUTION>", b"<SOLUTION>Solution corrig\xc3\xa9e</SOLUTION>")
    tc_path, _ = fixture_member(TC)
    deletions = f"{tc_path.removesuffix('.xml')}\n".encode()
    write_delta(d / "CASS_20261130-120000.tar.gz", {path: changed, "liste_suppression_cass.dat": deletions})

    db_path = tmp_path / "cass.sqlite"
    assert run(db_path, d).last_update == "20261130-120000"
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT solution, _archive FROM decisions WHERE id = ?", (CIV1,)).fetchone() == (
        "Solution corrigée", "CASS_20261130-120000.tar.gz")
    assert children(conn, CIV1) == (1, 3, 1)  # child rows replaced, not duplicated
    assert count(conn, where=f"id = '{TC}'") == 0
    assert children(conn, TC) == (0, 0, 0)
    assert count(conn) == 21 - 1
    conn.close()


def test_delta_older_than_global_is_ignored(tmp_path):
    d = tarballs(tmp_path, CASS_GLOBAL_ARCHIVE)
    tc_path, _ = fixture_member(TC)
    write_delta(d / "CASS_20261101-000000.tar.gz", {"liste_suppression_cass.dat": f"{tc_path}\n".encode()})
    db_path = tmp_path / "cass.sqlite"
    run(db_path, d)
    conn = sqlite3.connect(db_path)
    assert count(conn, where=f"id = '{TC}'") == 1
    assert count(conn) == 21
    conn.close()


def test_newer_global_rebuilds_base(tmp_path):
    d = tarballs(tmp_path, CASS_GLOBAL_ARCHIVE, CASS_DELTA_ARCHIVE)
    db_path = tmp_path / "cass.sqlite"
    run(db_path, d)
    shutil.copy(FIXTURES / CASS_GLOBAL_ARCHIVE, d / "Freemium_cass_global_20261201-000000.tar.gz")
    assert run(db_path, d).last_update == "20261201-000000"
    conn = sqlite3.connect(db_path)
    assert count(conn) == 21  # the older delta is not reapplied over the newer global archive
    assert not (tmp_path / "cass.sqlite.tmp").exists()
    conn.close()


# Errors

def test_no_archive(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(CassImportError, match="Aucune archive globale"):
        run(tmp_path / "cass.sqlite", tmp_path / "empty")


@pytest.mark.parametrize("xml, message", [
    (b"<oops>", "XML illisible"),
    (b"<TEXTE_JURI_ADMIN/>", "racine inattendue"),
    (b"<TEXTE_JURI_JUDI><META><META_COMMUN><ID>JURITEXT1</ID></META_COMMUN></META></TEXTE_JURI_JUDI>",
     "DATE_DEC manquant"),
])
def test_invalid_file_leaves_base_untouched(tmp_path, xml, message):
    d = tarballs(tmp_path, CASS_GLOBAL_ARCHIVE)
    db_path = tmp_path / "cass.sqlite"
    run(db_path, d)
    write_delta(d / "CASS_20261130-120000.tar.gz", {"cass/global/JURI/TEXT/x/JURITEXT1.xml": xml})
    with pytest.raises(CassImportError, match=message):
        run(db_path, d)
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT value FROM meta WHERE key = 'last_update'").fetchone()[0] == "20261108-140000"
    assert count(conn) == 21
    conn.close()


# Indexes and full-text index (ADR 0006)

def test_lc_indexes_present(cass_db):
    names = {r[0] for r in cass_db.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert set(CASS_INDEXES) <= names


@pytest.mark.parametrize(
    "index, sql",
    [
        ("lc_decisions_date", "SELECT id FROM decisions ORDER BY date_dec DESC LIMIT 20"),
        ("lc_decisions_juridiction_date",
         "SELECT id FROM decisions WHERE juridiction = 'Tribunal des conflits' ORDER BY date_dec DESC LIMIT 20"),
        ("lc_decisions_formation_date",
         "SELECT id FROM decisions WHERE formation = 'CHAMBRE_CIVILE_1' ORDER BY date_dec DESC LIMIT 20"),
        ("lc_decisions_numero", "SELECT id FROM decisions WHERE numero = 'P2000653'"),
        ("lc_decisions_ecli", "SELECT id FROM decisions WHERE ecli = 'ECLI:FR:CCASS:2009:C100481'"),
        ("lc_affaires_numero", "SELECT decision_id FROM affaires WHERE numero = '07-21881'"),
        ("lc_liens_cible", "SELECT decision_id FROM liens WHERE cible_id = 'JURITEXT000018641658'"),
    ],
)
def test_queries_use_their_index(cass_db, index, sql):
    plan = " ".join(r[3] for r in cass_db.execute("EXPLAIN QUERY PLAN " + sql))
    assert re.search(rf"INDEX {index}\b", plan), plan
    if " WHERE " in sql:
        assert "SCAN" not in plan, plan


@pytest.fixture
def cass_fts(cass_import):
    conn = sqlite3.connect(f"file:{cass_import[1]}?mode=ro", uri=True)
    yield conn
    conn.close()


def search(conn, query):
    return [r[0] for r in conn.execute(
        "SELECT id FROM decisions_fts WHERE decisions_fts MATCH ? ORDER BY rank", (query,))]


def test_fts_indexes_every_decision(cass_db, cass_fts):
    assert cass_fts.execute("SELECT count(*) FROM decisions_fts").fetchone()[0] == count(cass_db)


def test_fts_finds_decision_by_sommaire(cass_fts):
    assert TC in search(cass_fts, 'sommaire : "contrat d\'engagement maritime"')


def test_fts_sommaire_in_xml_order(cass_fts):
    sommaire = cass_fts.execute("SELECT sommaire FROM decisions_fts WHERE id = ?", (CIV1,)).fetchone()[0]
    assert sommaire.startswith("POUVOIRS DES JUGES - Excès de pouvoir")
    assert sommaire.count("\n") >= 1


def test_fts_ignores_accents(cass_fts):
    assert search(cass_fts, "separation") == search(cass_fts, "séparation") != []


def test_fts_text_is_clean(cass_fts):
    for (texte,) in cass_fts.execute("SELECT texte FROM decisions_fts"):
        assert "<br" not in texte and "&amp;" not in texte


def test_fts_decision_without_contenu(cass_fts):
    row = cass_fts.execute("SELECT titre, texte FROM decisions_fts WHERE id = ?", (NO_CONTENU,)).fetchone()
    assert row[0] and row[1].startswith("A rapprocher")


def test_fts_meta_matches_corpus(cass_import, cass_fts):
    meta = dict(cass_fts.execute("SELECT key, value FROM meta"))
    assert (meta["fonds"], meta["last_update"]) == ("CASS", cass_import[2].last_update)
    assert not cass_import[1].with_name(cass_import[1].name + ".tmp").exists()


def test_fts_rebuilt_after_delta(tmp_path):
    d = tarballs(tmp_path, CASS_GLOBAL_ARCHIVE)
    db_path = tmp_path / "cass.sqlite"
    run(db_path, d)
    shutil.copy(FIXTURES / CASS_DELTA_ARCHIVE, d / CASS_DELTA_ARCHIVE)
    run(db_path, d)
    conn = sqlite3.connect(db_path.with_name("cass-fts.sqlite"))
    assert conn.execute("SELECT value FROM meta WHERE key = 'last_update'").fetchone()[0] == "20261125-221117"
    assert conn.execute("SELECT count(*) FROM decisions_fts WHERE id = ?", (DELTA_ID,)).fetchone()[0] == 1
    conn.close()


def test_missing_fts_and_indexes_rebuilt_without_new_archive(tmp_path):
    d = tarballs(tmp_path, CASS_GLOBAL_ARCHIVE)
    db_path = tmp_path / "cass.sqlite"
    run(db_path, d)
    db_path.with_name("cass-fts.sqlite").unlink()
    conn = sqlite3.connect(db_path)
    conn.execute("DROP INDEX lc_affaires_numero")
    conn.close()
    run(db_path, d)
    assert db_path.with_name("cass-fts.sqlite").exists()
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'lc_affaires_numero'").fetchone()
    conn.close()
