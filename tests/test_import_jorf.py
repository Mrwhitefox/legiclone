import re
import shutil
import sqlite3

import libarchive
import pytest
from conftest import FIXTURES, JORF_DELTA_ARCHIVE, JORF_GLOBAL_ARCHIVE

from legiclone.importers.jorf import JORF_INDEXES, JorfImportError, import_jorf

SECTIONS = "JORFTEXT000048424562"  # 2 articles, then a section (Annexe) holding one article
SECTION = "JORFSCTA000048424567"
SECTION_ARTICLE = "JORFARTI000048424568"
NO_DATE_TEXTE = "JORFTEXT000000879333"  # DATE_TEXTE = 2999-01-01
NO_DATE_PUBLI = "JORFTEXT000000879112"  # DATE_PUBLI = 2999-01-01
DIRECTIVE = "JORFTEXT000000879161"
CODIFICATION = "JORFTEXT000000877840"
KALI = "JORFTEXT000000878230"
CP1252 = "JORFTEXT000000328058"  # &#156; in RECT or SM
ESCAPED_BR = "JORFTEXT000000879168"  # &lt;BR&gt; in RECT
JO_2023 = "JORFCONT000048424516"
JOCE = "JORFCONT000000001679"  # DATE_PUBLI = 2999-01-01, LIEN_TXT right under STRUCTURE_TXT
DELTA_TEXT = "JORFTEXT000055160377"  # in the delta, two sections

TEXT_COLUMNS = {
    "textes": ("titre", "titre_full", "notice", "visas", "signataires", "abro", "rect", "sm"),
    "articles": ("contenu",),
    "liens": ("dst_titre",),
    "conteneurs_sommaires": ("titre",),
}


def run(db_path, tarballs_dir):
    return import_jorf(db_path, tarballs_dir, db_path.with_name("jorf-fts.sqlite"))


def count(conn, table="textes", where="1"):
    return conn.execute(f"SELECT count(*) FROM {table} WHERE {where}").fetchone()[0]


def tarballs(tmp_path, *names):
    d = tmp_path / "tarballs"
    d.mkdir(exist_ok=True)
    for name in names:
        shutil.copy(FIXTURES / name, d / name)
    return d


def fixture_member(directory, object_id):
    """(path, bytes) of an object file of the sample global archive, e.g. `texte/version`, `JORFTEXT…`."""
    with libarchive.file_reader(str(FIXTURES / JORF_GLOBAL_ARCHIVE)) as reader:
        for entry in reader:
            if f"/{directory}/" in entry.pathname and entry.pathname.endswith(f"/{object_id}.xml"):
                return entry.pathname, b"".join(entry.get_blocks())
    raise LookupError(object_id)


def write_delta(path, files):
    """Synthetic delta archive: {member path: bytes}, under `<date>/` as DILA does."""
    root = path.name.removeprefix("JORF_").removesuffix(".tar.gz")
    with libarchive.file_writer(str(path), "ustar", "gzip") as writer:
        for name, data in files.items():
            writer.add_file_from_memory(f"{root}/{name}", len(data), data, permission=0o644)


def sommaire(conn, source):
    return [tuple(r) for r in conn.execute(
        "SELECT parent, element, niveau, num FROM sommaires WHERE _source = ? ORDER BY position", (source,))]


# Import of the fixtures

def test_global_then_delta(jorf_import, jorf_db):
    corpus = jorf_import[2]
    assert (corpus.fonds, corpus.last_update, corpus.corpus_date) == ("JORF", "20261129-002258", "2026-11-29")
    assert count(jorf_db) == 15 + 43
    assert count(jorf_db, where=f"_archive = '{JORF_DELTA_ARCHIVE}'") == 43
    assert (count(jorf_db, "articles"), count(jorf_db, "sections"), count(jorf_db, "conteneurs")) == (207, 3, 3)
    archives = [r[0] for r in jorf_db.execute("SELECT name FROM archives ORDER BY name")]
    assert archives == [JORF_DELTA_ARCHIVE, JORF_GLOBAL_ARCHIVE]
    meta = dict(jorf_db.execute("SELECT key, value FROM meta"))
    assert meta == {"fonds": "JORF", "schema_version": "1", "last_update": "20261129-002258"}


def test_struct_and_version_merged(jorf_db):
    t = jorf_db.execute("SELECT * FROM textes WHERE id = ?", (SECTIONS,)).fetchone()
    # From TEXTELR (chronicle)
    assert (t["nature"], t["nor"], t["date_texte"], t["date_publi"], t["num_parution"]) == (
        "ARRETE", "IOMA2234738A", "2023-11-15", "2023-11-19", "0268")
    # From TEXTE_VERSION
    assert t["titre"] == "Arrêté du 15 novembre 2023"
    assert t["ministere"] == "Ministère de l'intérieur et des outre-mer"
    assert t["id_eli"] == "https://www.legifrance.gouv.fr/eli/arrete/2023/11/15/IOMA2234738A/jo/texte"
    assert t["titre_full"] and t["_mtime"] > 0
    d = jorf_db.execute("SELECT num, nor, date_publi FROM textes WHERE id = ?", (DIRECTIVE,)).fetchone()
    assert tuple(d) == ("70-524", "31970L0524", "1970-12-14")


def test_no_state_nor_validity_columns(jorf_db):
    """ADR 0009: JORF stores neither state nor validity dates."""
    for table in ("textes", "articles", "sections"):
        columns = {r[1] for r in jorf_db.execute(f"PRAGMA table_info({table})")}
        assert not columns & {"etat", "date_debut", "date_fin", "debut", "fin"}, table


def test_sentinel_dates_are_null(jorf_db):
    assert jorf_db.execute("SELECT date_texte, date_publi FROM textes WHERE id = ?", (NO_DATE_TEXTE,)).fetchone()[:] == (
        None, "2001-11-09")
    assert jorf_db.execute("SELECT date_texte, date_publi FROM textes WHERE id = ?", (NO_DATE_PUBLI,)).fetchone()[:] == (
        "1961-01-06", None)
    jo = jorf_db.execute("SELECT titre, num, date_publi, id_eli FROM conteneurs WHERE id = ?", (JOCE,)).fetchone()
    assert tuple(jo) == ("JOCE", None, None, None)
    for table, column in (("textes", "date_texte"), ("textes", "date_publi"), ("conteneurs", "date_publi"),
                          ("versions_legi", "debut"), ("versions_legi", "fin"), ("liens", "dst_date")):
        assert count(jorf_db, table, f"{column} LIKE '2999%'") == 0, (table, column)


def test_empty_values_are_null(jorf_db):
    for table, columns in {
        "textes": ("nature", "num", "nor", "titre", "autorite", "ministere", "id_eli"),
        "articles": ("num", "type", "id_eli"),
        "sections": ("titre", "commentaire"),
    }.items():
        for column in columns:
            assert count(jorf_db, table, f"{column} = '' OR {column} != trim({column})") == 0, (table, column)
    # HTML is stored as in the XML, but an empty block is NULL.
    for table, column in (("textes", "notice"), ("textes", "tp"), ("textes", "sm"), ("articles", "contenu")):
        assert count(jorf_db, table, f"trim({column}) = ''") == 0, (table, column)


def test_articles(jorf_db):
    rows = jorf_db.execute(
        "SELECT id, num, type FROM articles WHERE cid = ? ORDER BY id", (SECTIONS,)).fetchall()
    assert [tuple(r) for r in rows] == [
        ("JORFARTI000048424565", "1", "AUTONOME"), ("JORFARTI000048424566", "2", "AUTONOME"),
        (SECTION_ARTICLE, None, "ENTIEREMENT_MODIF")]
    assert "<table" in jorf_db.execute(
        "SELECT contenu FROM articles WHERE id = 'JORFARTI000048424557'").fetchone()[0]
    # Every article and section hangs on a text of the base (flat archive: parent read in CONTEXTE).
    assert count(jorf_db, "articles", "cid NOT IN (SELECT id FROM textes)") == 0
    assert count(jorf_db, "sections", "cid NOT IN (SELECT id FROM textes)") == 0


def test_sommaire_of_text_and_section(jorf_db):
    assert sommaire(jorf_db, f"struct/{SECTIONS}") == [
        (None, "JORFARTI000048424565", None, "1"), (None, "JORFARTI000048424566", None, "2"), (None, SECTION, 1, None)]
    assert sommaire(jorf_db, f"section_ta/{SECTION}") == [(SECTION, SECTION_ARTICLE, None, None)]
    assert jorf_db.execute("SELECT cid, titre FROM sections WHERE id = ?", (SECTION,)).fetchone()[:] == (
        SECTIONS, "Annexe")
    roots = [r[0] for r in jorf_db.execute(
        "SELECT element FROM sommaires WHERE cid = ? AND parent IS NULL AND element LIKE 'JORFSCTA%' ORDER BY position",
        (DELTA_TEXT,))]
    assert roots == ["JORFSCTA000055160392", "JORFSCTA000055160393"]


def test_conteneur_sommaire(jorf_db):
    jo = jorf_db.execute("SELECT * FROM conteneurs WHERE id = ?", (JO_2023,)).fetchone()
    assert (jo["titre"], jo["num"], jo["date_publi"]) == ("JORF n°0268 du 19 novembre 2023", "0268", "2023-11-19")
    rows = [tuple(r) for r in jorf_db.execute(
        "SELECT position, parent_position, niveau, titre, texte_id FROM conteneurs_sommaires "
        "WHERE conteneur = ? ORDER BY position", (JO_2023,))]
    assert rows[0] == (0, None, 1, 'Journal officiel "Lois et Décrets"', None)
    assert rows[3][1:3] == (2, 4)
    assert rows[5][1] == 3 and rows[5][4] == "JORFTEXT000048424527"
    assert all(r[2] is None for r in rows if r[4])  # a text has no level, a heading has no text
    assert all(r[4] is None and r[3] for r in rows if r[2])
    assert SECTIONS in {r[4] for r in rows}
    joce = jorf_db.execute(
        "SELECT position, parent_position, texte_id FROM conteneurs_sommaires WHERE conteneur = ?", (JOCE,)).fetchall()
    assert [tuple(r) for r in joce] == [(0, None, DIRECTIVE)]


def test_versions_legi(jorf_db):
    rows = jorf_db.execute(
        "SELECT legi_id, debut, fin FROM versions_legi WHERE jorf_id = 'JORFTEXT000048424521'").fetchall()
    assert [tuple(r) for r in rows] == [("LEGITEXT000048425500", "2023-11-20", None)]
    article = jorf_db.execute(
        "SELECT legi_id, etat, num FROM versions_legi WHERE jorf_id = 'JORFARTI000048424526'").fetchone()
    assert tuple(article) == ("LEGIARTI000048425505", "VIGUEUR", "3")
    assert count(jorf_db, "versions_legi", "legi_id NOT LIKE 'LEGI%'") == 0  # the JORF version itself is not kept


def test_liens(jorf_db):
    assert count(jorf_db, "liens", f"src_id = '{CODIFICATION}' AND typelien = 'CODIFICATION'") == 384
    kali = jorf_db.execute(
        "SELECT * FROM liens WHERE src_id = ? AND dst_id LIKE 'KALIARTI%' LIMIT 1", (KALI,)).fetchone()
    assert (kali["typelien"], kali["sens"], kali["dst_cid"], kali["dst_date"], kali["dst_nature"]) == (
        "CITATION", "cible", "KALITEXT000005662030", "1994-12-21", "ACCORD")
    assert kali["dst_titre"] == "OPCA - CGM - art. Préambule (VE)"
    assert count(jorf_db, "liens") == 989


def test_cp1252_entities_repaired(jorf_db):
    for table, columns in TEXT_COLUMNS.items():
        for column in columns:
            for (value,) in jorf_db.execute(f"SELECT {column} FROM {table}"):
                assert not (value and re.search("[\u0080-\u009f]", value)), (table, column)
    t = jorf_db.execute("SELECT coalesce(rect, '') || coalesce(sm, '') FROM textes WHERE id = ?", (CP1252,)).fetchone()
    assert "mise en œuvre" in t[0]


def test_escaped_br_repaired(jorf_db):
    rect = jorf_db.execute("SELECT rect FROM textes WHERE id = ?", (ESCAPED_BR,)).fetchone()[0]
    assert "P8335.<br/>RECT." in rect
    for column in ("notice", "visas", "signataires", "abro", "rect", "sm"):
        assert count(jorf_db, where=f"{column} LIKE '%&lt;br%'") == 0, column


# Updates

def test_idempotent(tmp_path):
    d = tarballs(tmp_path, JORF_GLOBAL_ARCHIVE, JORF_DELTA_ARCHIVE)
    db_path = tmp_path / "jorf.sqlite"
    run(db_path, d)
    fts_path = db_path.with_name("jorf-fts.sqlite")
    before = db_path.read_bytes(), fts_path.read_bytes()
    assert run(db_path, d).last_update == "20261129-002258"
    assert (db_path.read_bytes(), fts_path.read_bytes()) == before


def test_delta_applied_on_existing_base(tmp_path):
    d = tarballs(tmp_path, JORF_GLOBAL_ARCHIVE)
    db_path = tmp_path / "jorf.sqlite"
    assert run(db_path, d).last_update == "20261108-140000"
    shutil.copy(FIXTURES / JORF_DELTA_ARCHIVE, d / JORF_DELTA_ARCHIVE)
    assert run(db_path, d).last_update == "20261129-002258"
    conn = sqlite3.connect(db_path)
    assert count(conn) == 58
    conn.close()


def test_delta_replaces_one_file_of_a_text(tmp_path):
    """A new TEXTE_VERSION updates its columns and links; the TEXTELR columns and sommaire are kept."""
    d = tarballs(tmp_path, JORF_GLOBAL_ARCHIVE)
    path, data = fixture_member("texte/version", SECTIONS)
    assert b"<TITRE>Arr\xc3\xaat\xc3\xa9 du 15 novembre 2023</TITRE>" in data
    changed = data.replace(b"<TITRE>Arr\xc3\xaat\xc3\xa9 du 15 novembre 2023</TITRE>", b"<TITRE>Titre corrig\xc3\xa9</TITRE>")
    write_delta(d / "JORF_20261130-120000.tar.gz", {path: changed})

    db_path = tmp_path / "jorf.sqlite"
    run(db_path, d)
    conn = sqlite3.connect(db_path)
    row = conn.execute("SELECT titre, nor, date_publi, _archive FROM textes WHERE id = ?", (SECTIONS,)).fetchone()
    assert row == ("Titre corrigé", "IOMA2234738A", "2023-11-19", "JORF_20261130-120000.tar.gz")
    assert len(sommaire(conn, f"struct/{SECTIONS}")) == 3
    links = count(conn, "liens", f"src_id = '{SECTIONS}'")
    conn.close()

    # The same file applied again in a later delta does not duplicate the links.
    write_delta(d / "JORF_20261201-120000.tar.gz", {path: changed})
    run(db_path, d)
    conn = sqlite3.connect(db_path)
    assert count(conn, "liens", f"src_id = '{SECTIONS}'") == links
    conn.close()


def test_struct_keeps_only_top_level_sections(tmp_path):
    d = tarballs(tmp_path, JORF_GLOBAL_ARCHIVE)
    path, data = fixture_member("texte/struct", SECTIONS)
    link = re.search(rb"<LIEN_SECTION_TA [^>]*>[^<]*</LIEN_SECTION_TA>", data).group(0)
    sub = link.replace(SECTION.encode(), b"JORFSCTA000099999999").replace(b'niv="1"', b'niv="2"')
    write_delta(d / "JORF_20261130-120000.tar.gz", {path: data.replace(link, link + sub)})
    db_path = tmp_path / "jorf.sqlite"
    run(db_path, d)
    conn = sqlite3.connect(db_path)
    assert [r[1] for r in sommaire(conn, f"struct/{SECTIONS}")] == [
        "JORFARTI000048424565", "JORFARTI000048424566", SECTION]
    conn.close()


def test_delta_deletes(tmp_path):
    d = tarballs(tmp_path, JORF_GLOBAL_ARCHIVE)
    paths = [fixture_member(directory, id_)[0].removesuffix(".xml") for directory, id_ in (
        ("texte/struct", SECTIONS), ("article", SECTION_ARTICLE), ("section_ta", SECTION), ("conteneur", JO_2023))]
    write_delta(d / "JORF_20261130-120000.tar.gz", {"liste_suppression_jorf.dat": "\n".join(paths).encode()})
    db_path = tmp_path / "jorf.sqlite"
    assert run(db_path, d).last_update == "20261130-120000"
    conn = sqlite3.connect(db_path)
    assert count(conn, where=f"id = '{SECTIONS}'") == 0
    assert count(conn, "liens", f"src_id = '{SECTIONS}'") == 0
    assert count(conn, "versions_legi", f"jorf_id IN ('{SECTIONS}', '{SECTION_ARTICLE}')") == 0
    assert count(conn, "articles", f"id = '{SECTION_ARTICLE}'") == 0
    assert count(conn, "articles", f"cid = '{SECTIONS}'") == 2  # not listed, kept
    assert count(conn, "sections") == 0
    assert count(conn, "sommaires", f"cid = '{SECTIONS}'") == 0
    assert count(conn, "conteneurs", f"id = '{JO_2023}'") == 0
    assert count(conn, "conteneurs_sommaires", f"conteneur = '{JO_2023}'") == 0
    assert count(conn) == 14
    conn.close()


def test_delta_older_than_global_is_ignored(tmp_path):
    d = tarballs(tmp_path, JORF_GLOBAL_ARCHIVE)
    path, _ = fixture_member("texte/struct", SECTIONS)
    write_delta(d / "JORF_20261101-000000.tar.gz", {"liste_suppression_jorf.dat": f"{path}\n".encode()})
    db_path = tmp_path / "jorf.sqlite"
    run(db_path, d)
    conn = sqlite3.connect(db_path)
    assert count(conn) == 15
    conn.close()


def test_newer_global_rebuilds_base(tmp_path):
    d = tarballs(tmp_path, JORF_GLOBAL_ARCHIVE, JORF_DELTA_ARCHIVE)
    db_path = tmp_path / "jorf.sqlite"
    run(db_path, d)
    shutil.copy(FIXTURES / JORF_GLOBAL_ARCHIVE, d / "Freemium_jorf_global_20261201-000000.tar.gz")
    assert run(db_path, d).last_update == "20261201-000000"
    conn = sqlite3.connect(db_path)
    assert count(conn) == 15  # the older delta is not reapplied over the newer global archive
    assert not (tmp_path / "jorf.sqlite.tmp").exists()
    conn.close()


# Errors

def test_no_archive(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(JorfImportError, match="Aucune archive globale"):
        run(tmp_path / "jorf.sqlite", tmp_path / "empty")


@pytest.mark.parametrize("xml, message", [
    (b"<oops>", "XML illisible"),
    (b"<TEXTE_JURI_JUDI/>", "racine inattendue"),
    (b"<TEXTELR><META><META_COMMUN><ID/></META_COMMUN></META></TEXTELR>", "ID manquant"),
    (b"<ARTICLE><META><META_COMMUN><ID>JORFARTI1</ID></META_COMMUN></META></ARTICLE>", "texte parent"),
])
def test_invalid_file_leaves_base_untouched(tmp_path, xml, message):
    d = tarballs(tmp_path, JORF_GLOBAL_ARCHIVE)
    db_path = tmp_path / "jorf.sqlite"
    run(db_path, d)
    write_delta(d / "JORF_20261130-120000.tar.gz", {"jorf/global/article/JORF/ARTI/x/JORFARTI1.xml": xml})
    with pytest.raises(JorfImportError, match=message):
        run(db_path, d)
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT value FROM meta WHERE key = 'last_update'").fetchone()[0] == "20261108-140000"
    assert count(conn) == 15
    conn.close()


def test_eli_files_ignored(tmp_path):
    """`eli/…/versions.xml` (some empty, root VERSIONS or ID) are not objects of the base."""
    d = tarballs(tmp_path, JORF_GLOBAL_ARCHIVE)
    write_delta(d / "JORF_20261130-120000.tar.gz", {"jorf/global/eli/decret/2026/1/1/X/jo/texte/versions.xml": b""})
    db_path = tmp_path / "jorf.sqlite"
    assert run(db_path, d).last_update == "20261130-120000"


# Indexes and full-text index (ADR 0006)

NOTICE_TEXT = "JORFTEXT000055160117"  # in the delta, with a notice


def test_lc_indexes_present(jorf_db):
    names = {r[0] for r in jorf_db.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert set(JORF_INDEXES) <= names


@pytest.mark.parametrize(
    "index, sql",
    [
        ("lc_articles_cid", f"SELECT id FROM articles WHERE cid = '{SECTIONS}'"),
        ("lc_sections_cid", f"SELECT id FROM sections WHERE cid = '{SECTIONS}'"),
        ("lc_sommaires_root",
         f"SELECT element FROM sommaires WHERE cid = '{SECTIONS}' AND parent IS NULL ORDER BY position"),
        ("lc_sommaires_parent", f"SELECT element FROM sommaires WHERE parent = '{SECTION}' ORDER BY position"),
        ("lc_sommaires_source", f"DELETE FROM sommaires WHERE _source = 'struct/{SECTIONS}'"),
        ("lc_textes_nor", "SELECT id FROM textes WHERE nor = 'RCAR2631668S'"),
        ("lc_textes_nature_num", "SELECT id FROM textes WHERE nature = 'DECISION' AND num = '2026-CF-06'"),
        ("lc_textes_date_id", "SELECT id FROM textes ORDER BY date_publi DESC, id DESC LIMIT 20"),
        ("lc_conteneurs_date", "SELECT id FROM conteneurs ORDER BY date_publi DESC LIMIT 20"),
        ("lc_conteneurs_sommaires",
         f"SELECT titre FROM conteneurs_sommaires WHERE conteneur = '{JO_2023}' ORDER BY position"),
        ("lc_conteneurs_texte", f"SELECT conteneur FROM conteneurs_sommaires WHERE texte_id = '{DIRECTIVE}'"),
        ("lc_versions_jorf", f"SELECT legi_id FROM versions_legi WHERE jorf_id = '{SECTION_ARTICLE}'"),
        ("lc_versions_legi", "SELECT jorf_id FROM versions_legi WHERE legi_id = 'LEGIARTI000006274444'"),
        ("lc_liens_src", f"SELECT * FROM liens WHERE src_id = '{CODIFICATION}'"),
    ],
)
def test_queries_use_their_index(unanalyzed_db, index, sql):
    plan = " ".join(r[3] for r in unanalyzed_db.execute(f"EXPLAIN QUERY PLAN {sql}"))
    assert re.search(rf"INDEX {index}\b", plan), plan
    assert "TEMP B-TREE" not in plan, plan


@pytest.fixture(scope="module")
def unanalyzed_db(jorf_import, tmp_path_factory):
    """Copy of the fixture base without planner statistics: on the real corpus the indexes win, on a few rows a scan may."""
    path = tmp_path_factory.mktemp("jorf_plans") / "jorf.sqlite"
    shutil.copy(jorf_import[0], path)
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE sqlite_stat1")
    conn.commit()
    conn.close()
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    yield conn
    conn.close()


def test_delete_indexes_created_with_schema(tmp_path, monkeypatch):
    """The global import replaces dependent rows file by file: their keys are indexed before the first file."""
    from legiclone.importers import jorf

    monkeypatch.setattr(jorf, "create_indexes", lambda conn: None)
    db_path = tmp_path / "jorf.sqlite"
    run(db_path, tarballs(tmp_path, JORF_GLOBAL_ARCHIVE))
    conn = sqlite3.connect(db_path)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    conn.close()
    assert names >= {"lc_sommaires_source", "lc_conteneurs_sommaires", "lc_versions_jorf", "lc_liens_src"}
    assert "lc_textes_nor" not in names


@pytest.fixture
def jorf_fts(jorf_import):
    conn = sqlite3.connect(f"file:{jorf_import[1]}?mode=ro", uri=True)
    yield conn
    conn.close()


def search(conn, table, query):
    return [r[0] for r in conn.execute(f"SELECT id FROM {table} WHERE {table} MATCH ? ORDER BY rank", (query,))]


def test_fts_indexes_every_article_and_text(jorf_db, jorf_fts):
    assert count(jorf_fts, "articles_fts") == count(jorf_db, "articles")
    assert count(jorf_fts, "textes_fts") == count(jorf_db, "textes")


def test_fts_finds_article(jorf_fts):
    assert SECTION_ARTICLE in search(jorf_fts, "articles_fts", '"bonification indiciaire"')


def test_fts_article_carries_its_text(jorf_fts):
    row = jorf_fts.execute("SELECT cid, nature, date_publi FROM articles_fts WHERE id = ?",
                           (SECTION_ARTICLE,)).fetchone()
    assert row == (SECTIONS, "ARRETE", "2023-11-19")


def test_fts_finds_text_by_notice(jorf_fts):
    assert search(jorf_fts, "textes_fts", 'texte : "épargne réglementée"') == [NOTICE_TEXT]


def test_fts_finds_text_by_title(jorf_fts):
    assert NOTICE_TEXT in search(jorf_fts, "textes_fts", "titre : controle")


def test_fts_ignores_accents(jorf_fts):
    assert search(jorf_fts, "textes_fts", "reglementee") == search(jorf_fts, "textes_fts", "réglementée") != []


def test_fts_text_is_clean(jorf_fts):
    for table in ("articles_fts", "textes_fts"):
        for (texte,) in jorf_fts.execute(f"SELECT texte FROM {table}"):
            assert "<" not in texte and "&lt;" not in texte


def test_fts_meta_matches_corpus(jorf_import, jorf_fts):
    meta = dict(jorf_fts.execute("SELECT key, value FROM meta"))
    assert meta["fonds"] == "JORF"
    assert meta["last_update"] == jorf_import[2].last_update


def test_fts_rebuilt_after_delta(tmp_path):
    d = tarballs(tmp_path, JORF_GLOBAL_ARCHIVE)
    db_path = tmp_path / "jorf.sqlite"
    run(db_path, d)
    shutil.copy(FIXTURES / JORF_DELTA_ARCHIVE, d / JORF_DELTA_ARCHIVE)
    run(db_path, d)
    conn = sqlite3.connect(db_path.with_name("jorf-fts.sqlite"))
    assert conn.execute("SELECT value FROM meta WHERE key = 'last_update'").fetchone()[0] == "20261129-002258"
    assert count(conn, "textes_fts", f"id = '{DELTA_TEXT}'") == 1
    conn.close()


def test_missing_fts_and_indexes_rebuilt_without_new_archive(tmp_path):
    d = tarballs(tmp_path, JORF_GLOBAL_ARCHIVE)
    db_path = tmp_path / "jorf.sqlite"
    run(db_path, d)
    db_path.with_name("jorf-fts.sqlite").unlink()
    conn = sqlite3.connect(db_path)
    conn.execute("DROP INDEX lc_textes_nor")
    conn.close()
    run(db_path, d)
    assert db_path.with_name("jorf-fts.sqlite").exists()
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'lc_textes_nor'").fetchone()
    conn.close()


def test_obsolete_date_index_replaced_without_new_archive(tmp_path):
    d = tarballs(tmp_path, JORF_GLOBAL_ARCHIVE)
    db_path = tmp_path / "jorf.sqlite"
    run(db_path, d)
    conn = sqlite3.connect(db_path)  # a base imported before lc_textes_date_id
    conn.execute("DROP INDEX lc_textes_date_id")
    conn.execute("CREATE INDEX lc_textes_date ON textes (date_publi)")
    conn.commit()
    conn.close()
    run(db_path, d)
    conn = sqlite3.connect(db_path)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    conn.close()
    assert "lc_textes_date_id" in names and "lc_textes_date" not in names


def test_double_escaped_entities_repaired(jorf_db):
    for table, columns in TEXT_COLUMNS.items():
        for column in columns:
            for (value,) in jorf_db.execute(f"SELECT {column} FROM {table}"):
                assert not (value and re.search(r"&amp;(#?\w+);", value)), (table, column)
