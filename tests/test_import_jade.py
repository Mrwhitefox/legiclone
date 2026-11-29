import re
import shutil
import sqlite3

import libarchive
import pytest

from conftest import FIXTURES, JADE_DELTA_ARCHIVE, JADE_GLOBAL_ARCHIVE
from legiclone.importers.jade import JADE_INDEXES, JadeImportError, import_jade, normalize_juridiction, split_numero

CE_2012 = "CETATEXT000025402136"  # « Conseil d'État », ECLI
CE_DEUX_NUMEROS = "CETATEXT000007640101"  # 82263 82278, CONTENU vide
CE_POINT_EXCL = "CETATEXT000007606290"  # « 63099 ! 58711 »
CE_2999 = "CETATEXT000008050846"  # DATE_DEC bouche-trou 2999-01-01
TC_1873 = "CETATEXT000007605886"
TC = "CETATEXT000007604244"
CAA_VERSAILLES = "CETATEXT000007422412"  # publiée, <br> échappé dans CITATION_JP
CAA_LIEN = "CETATEXT000007423955"  # LIEN CITATION
CAA_QUATRE = "CETATEXT000007426994"  # quatre numéros
CAA_CP1252 = "CETATEXT000007441907"  # &#133; &#147; &#148;, 01PA03752 partagé
TA_LYON = "CETATEXT000008210002"  # sans numéro
CAA_INEDITE = "CETATEXT000037549013"  # « CAA de MARSEILLE », inédite
GLOBAL_COUNT, DELTA_COUNT = 23, 64

# C1 characters that fix_cp1252 repairs (0x81, 0x8D, 0x90, 0x9D are undefined in cp1252 and stay as they are).
C1_RE = re.compile("[\u0080\u0082-\u008c\u008e\u008f\u0091-\u009c\u009e\u009f]")
TEXT_COLUMNS = {
    "decisions": ("titre", "solution", "formation", "type_rec", "president", "rapporteur", "commissaire_gvt",
                  "avocats", "contenu", "citation_jp"),
    "sommaires": ("texte",),
    "liens": ("texte",),
}


def run(db_path, tarballs_dir):
    return import_jade(db_path, tarballs_dir, db_path.with_name("jade-fts.sqlite"))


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
    with libarchive.file_reader(str(FIXTURES / JADE_GLOBAL_ARCHIVE)) as reader:
        for entry in reader:
            if entry.pathname.endswith(f"/{decision_id}.xml"):
                return entry.pathname, b"".join(entry.get_blocks())
    raise LookupError(decision_id)


def write_delta(path, files):
    """Synthetic delta archive: {member path: bytes}, under `<date>/` as DILA does."""
    root = path.name.removeprefix("JADE_").removesuffix(".tar.gz")
    with libarchive.file_writer(str(path), "ustar", "gzip") as writer:
        for name, data in files.items():
            writer.add_file_from_memory(f"{root}/{name}", len(data), data, permission=0o644)


def children(conn, decision_id):
    return tuple(count(conn, t, f"decision_id = '{decision_id}'") for t in ("requetes", "sommaires", "liens"))


def value(conn, column, decision_id):
    return conn.execute(f"SELECT {column} FROM decisions WHERE id = ?", (decision_id,)).fetchone()[0]


# Import of the fixtures

def test_global_then_delta(jade_import, jade_db):
    corpus = jade_import[2]
    assert (corpus.fonds, corpus.last_update, corpus.corpus_date) == ("JADE", "20261128-212330", "2026-11-28")
    assert count(jade_db) == GLOBAL_COUNT + DELTA_COUNT
    assert count(jade_db, where=f"_archive = '{JADE_DELTA_ARCHIVE}'") == DELTA_COUNT
    archives = [r[0] for r in jade_db.execute("SELECT name FROM archives ORDER BY name")]
    assert archives == [JADE_DELTA_ARCHIVE, JADE_GLOBAL_ARCHIVE]
    meta = dict(jade_db.execute("SELECT key, value FROM meta"))
    assert meta == {"fonds": "JADE", "schema_version": "1", "last_update": "20261128-212330"}


def test_decision_fields(jade_db):
    d = jade_db.execute("SELECT * FROM decisions WHERE id = ?", (CE_2012,)).fetchone()
    assert (d["juridiction"], d["juridiction_brute"], d["degre"]) == ("Conseil d'État", "Conseil d'État", "CE")
    assert (d["numero"], d["date_dec"], d["type_rec"]) == ("333713", "2012-02-22", "Plein contentieux")
    assert d["formation"] == "4ème et 5ème sous-sections réunies"
    assert (d["publie"], d["publi_recueil"]) == (1, "A")
    assert d["ecli"] == "ECLI:FR:CESSR:2012:333713.20120222"
    assert d["commissaire_gvt"] == "Mme Gaëlle Dumortier" and d["avocats"].startswith("SCP WAQUET")
    assert "<br" in d["contenu"] and d["citation_jp"]
    assert d["_archive"] == JADE_GLOBAL_ARCHIVE and d["_mtime"] > 0

    caa = jade_db.execute("SELECT * FROM decisions WHERE id = ?", (CAA_VERSAILLES,)).fetchone()
    assert (caa["juridiction"], caa["degre"]) == ("Cour administrative d'appel de Versailles", "CAA")
    assert (caa["formation"], caa["solution"], caa["ecli"]) == ("3EME CHAMBRE", "Satisfaction partielle", None)


def test_empty_values_are_null(jade_db):
    ta = jade_db.execute("SELECT * FROM decisions WHERE id = ?", (TA_LYON,)).fetchone()
    assert (ta["numero"], ta["formation"]) == (None, None)
    assert children(jade_db, TA_LYON)[0] == 0
    assert value(jade_db, "contenu", CE_DEUX_NUMEROS) is None  # imported anyway
    assert value(jade_db, "titre", CE_DEUX_NUMEROS)
    assert count(jade_db, where="titre != trim(titre) OR titre = ''") == 0
    for column in ("formation", "numero", "solution", "type_rec", "ecli", "publi_recueil", "avocats", "contenu"):
        assert count(jade_db, where=f"{column} = ''") == 0, column


def test_dates(jade_db):
    assert value(jade_db, "date_dec", CE_2999) is None  # placeholder 2999-01-01
    assert value(jade_db, "date_dec", TC_1873) == "1873-02-08"
    assert count(jade_db, where="date_dec IS NULL") == 1
    assert count(jade_db, where="date_dec NOT GLOB '[12][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]'") == 0


def test_publie_read_from_path(jade_db):
    rows = jade_db.execute("SELECT publie, count(*) FROM decisions WHERE _archive = ? GROUP BY 1",
                           (JADE_GLOBAL_ARCHIVE,)).fetchall()
    assert [tuple(r) for r in rows] == [(0, 3), (1, 20)]
    assert value(jade_db, "publie", CAA_INEDITE) == 0


def test_requetes(jade_db):
    def requetes(decision_id):
        return [r[0] for r in jade_db.execute(
            "SELECT numero FROM requetes WHERE decision_id = ? ORDER BY numero", (decision_id,))]

    assert requetes(CE_DEUX_NUMEROS) == ["82263", "82278"]
    assert requetes(CE_POINT_EXCL) == ["58711", "63099"]
    assert value(jade_db, "numero", CE_POINT_EXCL) == "63099 ! 58711"  # raw value kept
    assert requetes(CAA_QUATRE) == ["89PA02668", "89PA02675", "90PA00259", "90PA00260"]
    assert requetes(TC_1873) == ["00012"]
    assert count(jade_db, "requetes", "numero = '01PA03752'") == 2


@pytest.mark.parametrize("numero, expected", [
    (None, []),
    ("519471", ["519471"]),
    ("89NT00873 89NT00876", ["89NT00873", "89NT00876"]),
    ("63099 ! 58711", ["63099", "58711"]),
    ("1, 2; 2", ["1", "2"]),
    ("! -", []),
])
def test_split_numero(numero, expected):
    assert split_numero(numero) == expected


@pytest.mark.parametrize("raw, expected", [
    ("Conseil d'Etat", ("Conseil d'État", "CE")),
    ("CONSEIL D'ÉTAT", ("Conseil d'État", "CE")),
    ("Conseil d’État", ("Conseil d'État", "CE")),
    ("CAA de MARSEILLE", ("Cour administrative d'appel de Marseille", "CAA")),
    ("COUR ADMINISTRATIVE D'APPEL DE NANCY", ("Cour administrative d'appel de Nancy", "CAA")),
    ("Cour administrative d'appel", ("Cour administrative d'appel", "CAA")),
    ("TA de FORT-DE-FRANCE", ("Tribunal administratif de Fort-de-France", "TA")),
    ("TRIBUNAL ADMINISTRATIF DE LA RÉUNION", ("Tribunal administratif de La Réunion", "TA")),
    ("Tribunal administratif de Châlons-en-Champagne", ("Tribunal administratif de Châlons-en-Champagne", "TA")),
    ("TRIBUNAL DES CONFLITS", ("Tribunal des conflits", "TC")),
    ("Commission X", ("Commission X", None)),
    (None, (None, None)),
])
def test_normalize_juridiction(raw, expected):
    assert normalize_juridiction(raw) == expected


def test_every_fixture_juridiction_recognised(jade_db):
    assert count(jade_db, where="degre IS NULL OR juridiction IS NULL") == 0
    assert {r[0] for r in jade_db.execute("SELECT DISTINCT degre FROM decisions")} == {"CE", "CAA", "TA", "TC"}
    assert value(jade_db, "juridiction", TC) == "Tribunal des conflits"
    assert value(jade_db, "juridiction", TA_LYON) == "Tribunal administratif de Lyon"


def test_sommaires_in_xml_order(jade_db):
    rows = jade_db.execute(
        "SELECT rang, balise, type, sid FROM sommaires WHERE decision_id = ? ORDER BY rang",
        (CAA_VERSAILLES,)).fetchall()
    assert [tuple(r) for r in rows] == [(0, "SCT", "PRINCIPAL", "8AA"), (1, "ANA", None, "9AA")]
    assert jade_db.execute("SELECT texte FROM sommaires WHERE decision_id = ? AND rang = 1",
                           (CAA_VERSAILLES,)).fetchone()[0].startswith("z39-02-005z")  # marker kept


def test_liens(jade_db):
    rows = jade_db.execute(
        "SELECT typelien, cible_id, date, texte FROM liens WHERE decision_id = ? ORDER BY rang",
        (CAA_LIEN,)).fetchall()
    assert tuple(rows[0]) == ("CITATION", None, None, "CGI 235 quater par. I bis,1649 quinquies E")
    assert count(jade_db, "liens", "typelien != 'CITATION' OR cible_id IS NOT NULL OR date IS NOT NULL") == 0


def test_cp1252_entities_repaired(jade_db):
    for table, columns in TEXT_COLUMNS.items():
        for column in columns:
            for (text,) in jade_db.execute(f"SELECT {column} FROM {table} WHERE {column} IS NOT NULL"):
                assert not C1_RE.search(text), (table, column)
    contenu = value(jade_db, "contenu", CAA_CP1252)
    assert "…" in contenu and "“" in contenu and "”" in contenu
    assert "L.761-1 du code de justice" in contenu  # &#143; used as a hyphen


def test_double_escaped_br_repaired(jade_db):
    assert count(jade_db, where="contenu LIKE '%&lt;br%' OR citation_jp LIKE '%&lt;br%'") == 0
    assert value(jade_db, "citation_jp", CAA_VERSAILLES).endswith("Telekom Austria AG.<br/>")


# Updates

def test_idempotent(tmp_path):
    d = tarballs(tmp_path, JADE_GLOBAL_ARCHIVE, JADE_DELTA_ARCHIVE)
    db_path = tmp_path / "jade.sqlite"
    run(db_path, d)
    fts_path = db_path.with_name("jade-fts.sqlite")
    before = db_path.read_bytes(), fts_path.read_bytes()
    assert run(db_path, d).last_update == "20261128-212330"
    assert (db_path.read_bytes(), fts_path.read_bytes()) == before


def test_delta_applied_on_existing_base(tmp_path):
    d = tarballs(tmp_path, JADE_GLOBAL_ARCHIVE)
    db_path = tmp_path / "jade.sqlite"
    assert run(db_path, d).last_update == "20261108-140000"
    shutil.copy(FIXTURES / JADE_DELTA_ARCHIVE, d / JADE_DELTA_ARCHIVE)
    assert run(db_path, d).last_update == "20261128-212330"
    conn = sqlite3.connect(db_path)
    assert count(conn) == GLOBAL_COUNT + DELTA_COUNT
    conn.close()


def test_delta_replaces_and_deletes(tmp_path):
    d = tarballs(tmp_path, JADE_GLOBAL_ARCHIVE)
    path, data = fixture_member(CE_DEUX_NUMEROS)
    assert b"<SOLUTION>Annulation partielle</SOLUTION>" in data and "/publie/" in path
    changed = data.replace(b"<SOLUTION>Annulation partielle</SOLUTION>",
                           b"<SOLUTION>Solution corrig\xc3\xa9e</SOLUTION>")
    tc_path, _ = fixture_member(TC)
    deletions = f"{tc_path.removesuffix('.xml')}\n".encode()
    write_delta(d / "JADE_20261130-120000.tar.gz", {
        path.replace("/publie/", "/inedit/"): changed,
        "liste_suppression_jade.dat": deletions,
    })

    db_path = tmp_path / "jade.sqlite"
    assert run(db_path, d).last_update == "20261130-120000"
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT solution, publie, _archive FROM decisions WHERE id = ?", (CE_DEUX_NUMEROS,)
                        ).fetchone() == ("Solution corrigée", 0, "JADE_20261130-120000.tar.gz")
    assert children(conn, CE_DEUX_NUMEROS)[0] == 2  # child rows replaced, not duplicated
    assert count(conn, where=f"id = '{TC}'") == 0
    assert children(conn, TC) == (0, 0, 0)
    assert count(conn) == GLOBAL_COUNT - 1
    conn.close()


def test_delta_older_than_global_is_ignored(tmp_path):
    d = tarballs(tmp_path, JADE_GLOBAL_ARCHIVE)
    tc_path, _ = fixture_member(TC)
    write_delta(d / "JADE_20261101-000000.tar.gz", {"liste_suppression_jade.dat": f"{tc_path}\n".encode()})
    db_path = tmp_path / "jade.sqlite"
    run(db_path, d)
    conn = sqlite3.connect(db_path)
    assert count(conn, where=f"id = '{TC}'") == 1
    assert count(conn) == GLOBAL_COUNT
    conn.close()


def test_newer_global_rebuilds_base(tmp_path):
    d = tarballs(tmp_path, JADE_GLOBAL_ARCHIVE, JADE_DELTA_ARCHIVE)
    db_path = tmp_path / "jade.sqlite"
    run(db_path, d)
    shutil.copy(FIXTURES / JADE_GLOBAL_ARCHIVE, d / "Freemium_jade_global_20261201-000000.tar.gz")
    assert run(db_path, d).last_update == "20261201-000000"
    conn = sqlite3.connect(db_path)
    assert count(conn) == GLOBAL_COUNT  # the older delta is not reapplied over the newer global archive
    assert not (tmp_path / "jade.sqlite.tmp").exists()
    conn.close()


# Errors

def test_no_archive(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(JadeImportError, match="Aucune archive globale"):
        run(tmp_path / "jade.sqlite", tmp_path / "empty")


def test_not_a_jade_base(tmp_path, cass_import):
    d = tarballs(tmp_path, JADE_DELTA_ARCHIVE)
    db_path = tmp_path / "jade.sqlite"
    shutil.copy(cass_import[0], db_path)
    with pytest.raises(JadeImportError, match="pas une base JADE"):
        run(db_path, d)


@pytest.mark.parametrize("xml, message", [
    (b"<oops>", "XML illisible"),
    (b"<TEXTE_JURI_JUDI/>", "racine inattendue"),
    (b"<TEXTE_JURI_ADMIN><META><META_COMMUN><ID/></META_COMMUN></META></TEXTE_JURI_ADMIN>", "ID manquant"),
])
def test_invalid_file_leaves_base_untouched(tmp_path, xml, message):
    d = tarballs(tmp_path, JADE_GLOBAL_ARCHIVE)
    db_path = tmp_path / "jade.sqlite"
    run(db_path, d)
    write_delta(d / "JADE_20261130-120000.tar.gz", {"jade/global/inedit/CETA/TEXT/x/CETATEXT1.xml": xml})
    with pytest.raises(JadeImportError, match=message):
        run(db_path, d)
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT value FROM meta WHERE key = 'last_update'").fetchone()[0] == "20261108-140000"
    assert count(conn) == GLOBAL_COUNT
    conn.close()


# Indexes and full-text index (ADR 0006)

def test_lc_indexes_present(jade_db):
    names = {r[0] for r in jade_db.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert set(JADE_INDEXES) <= names


@pytest.mark.parametrize(
    "index, sql",
    [
        ("lc_decisions_date", "SELECT id FROM decisions ORDER BY date_dec DESC LIMIT 20"),
        ("lc_decisions_degre_date", "SELECT id FROM decisions WHERE degre = 'TC' ORDER BY date_dec DESC LIMIT 20"),
        ("lc_decisions_juridiction_date",
         "SELECT id FROM decisions WHERE juridiction = 'Conseil d''État' ORDER BY date_dec DESC LIMIT 20"),
        ("lc_decisions_numero", "SELECT id FROM decisions WHERE numero = '333713'"),
        ("lc_decisions_ecli", "SELECT id FROM decisions WHERE ecli = 'ECLI:FR:CESSR:2012:333713.20120222'"),
        ("lc_requetes_numero", "SELECT decision_id FROM requetes WHERE numero = '82278'"),
    ],
)
def test_queries_use_their_index(jade_db, index, sql):
    plan = " ".join(r[3] for r in jade_db.execute("EXPLAIN QUERY PLAN " + sql))
    assert re.search(rf"INDEX {index}\b", plan), plan
    if " WHERE " in sql:
        assert "SCAN" not in plan, plan


@pytest.fixture
def jade_fts(jade_import):
    conn = sqlite3.connect(f"file:{jade_import[1]}?mode=ro", uri=True)
    yield conn
    conn.close()


def search(conn, query):
    return [r[0] for r in conn.execute(
        "SELECT id FROM decisions_fts WHERE decisions_fts MATCH ? ORDER BY rank", (query,))]


def test_fts_indexes_every_decision(jade_db, jade_fts):
    assert jade_fts.execute("SELECT count(*) FROM decisions_fts").fetchone()[0] == count(jade_db)


def test_fts_finds_decision_by_sommaire(jade_fts):
    assert CE_2012 in search(jade_fts, 'sommaire : "procédure abusive"')


def test_fts_sommaire_in_xml_order(jade_fts):
    sommaire = jade_fts.execute("SELECT sommaire FROM decisions_fts WHERE id = ?", (CE_2012,)).fetchone()[0]
    assert sommaire.startswith("37-04-04-01 JURIDICTIONS ADMINISTRATIVES ET JUDICIAIRES")
    assert sommaire.count("\n") == 5  # 3 SCT + 3 ANA


def test_fts_unindexed_columns(jade_fts):
    row = jade_fts.execute(
        "SELECT numero, degre, date_dec, juridiction FROM decisions_fts WHERE id = ?", (CE_2012,)).fetchone()
    assert row == ("333713", "CE", "2012-02-22", "Conseil d'État")


def test_fts_ignores_accents(jade_fts):
    assert search(jade_fts, "arrete") == search(jade_fts, "arrêté") != []


def test_fts_text_is_clean(jade_fts):
    for (texte,) in jade_fts.execute("SELECT texte FROM decisions_fts"):
        assert "<br" not in texte and "&amp;" not in texte and "&lt;" not in texte


def test_fts_decision_without_contenu(jade_fts):
    row = jade_fts.execute("SELECT titre, texte FROM decisions_fts WHERE id = ?", (CE_DEUX_NUMEROS,)).fetchone()
    assert row[0].startswith("Conseil d'Etat") and row[1] == ""


def test_fts_meta_matches_corpus(jade_import, jade_fts):
    meta = dict(jade_fts.execute("SELECT key, value FROM meta"))
    assert (meta["fonds"], meta["last_update"]) == ("JADE", jade_import[2].last_update)
    assert not jade_import[1].with_name(jade_import[1].name + ".tmp").exists()


def test_fts_rebuilt_after_delta(tmp_path):
    d = tarballs(tmp_path, JADE_GLOBAL_ARCHIVE)
    db_path = tmp_path / "jade.sqlite"
    run(db_path, d)
    shutil.copy(FIXTURES / JADE_DELTA_ARCHIVE, d / JADE_DELTA_ARCHIVE)
    run(db_path, d)
    conn = sqlite3.connect(db_path.with_name("jade-fts.sqlite"))
    assert conn.execute("SELECT value FROM meta WHERE key = 'last_update'").fetchone()[0] == "20261128-212330"
    assert conn.execute("SELECT count(*) FROM decisions_fts").fetchone()[0] == GLOBAL_COUNT + DELTA_COUNT
    conn.close()


def test_missing_fts_and_indexes_rebuilt_without_new_archive(tmp_path):
    d = tarballs(tmp_path, JADE_GLOBAL_ARCHIVE)
    db_path = tmp_path / "jade.sqlite"
    run(db_path, d)
    db_path.with_name("jade-fts.sqlite").unlink()
    conn = sqlite3.connect(db_path)
    conn.execute("DROP INDEX lc_requetes_numero")
    conn.close()
    run(db_path, d)
    assert db_path.with_name("jade-fts.sqlite").exists()
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'lc_requetes_numero'").fetchone()
    conn.close()
