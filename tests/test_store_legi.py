import re
import shutil
import sqlite3
from pathlib import Path

import pytest

from legiclone.importers.legi import LegiImportError
from legiclone.store.legi import SENTINEL, LegiStore, SearchUnavailable, fts_query

CODE_CIVIL = "LEGITEXT000006070721"
LOI_70_1208 = "JORFTEXT000000874448"
ART_1240 = "LEGIARTI000032041571"
CHAPITRE_1ER = "LEGISCTA000032021488"


# Corpus

def test_corpus_source(legi_store):
    assert legi_store.corpus.corpus_date == "2026-11-16"
    assert legi_store.corpus.source == "DILA, fonds LEGI (open data Légifrance), corpus du 2026-11-16"


def test_unknown_schema_refused(legi_import, tmp_path):
    db_path = tmp_path / "legi.sqlite"
    shutil.copy(legi_import[0], db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE db_meta SET value = 7 WHERE key = 'schema_version'")
    with pytest.raises(LegiImportError, match="Schéma legi.py inattendu"):
        LegiStore(db_path)


def test_missing_indexes_refused(legi_import, tmp_path):
    db_path = tmp_path / "legi.sqlite"
    shutil.copy(legi_import[0], db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute("DROP INDEX lc_sommaires_root")
    with pytest.raises(LegiImportError, match=r"manquants \(lc_sommaires_root\) : relancer l'import"):
        LegiStore(db_path)


# Article at a date

def test_article_1240_at_2020(legi_store):
    art = legi_store.article_at(CODE_CIVIL, "1240", "2020-01-01")
    assert art.id == ART_1240
    assert (art.state, art.state_inferred) == ("VIGUEUR", False)
    assert (art.valid_from, art.valid_until) == ("2016-10-01", None)
    assert art.text.startswith("Tout fait quelconque de l'homme")
    assert art.text_title == "Code civil"
    assert art.section_id == CHAPITRE_1ER


def test_article_1240_before_2016_is_another_article(legi_store):
    art = legi_store.article_at(CODE_CIVIL, "1240", "2010-01-01")
    assert art.id == "LEGIARTI000006437044"
    assert (art.state, art.valid_until) == ("MODIFIE", "2016-10-01")


@pytest.mark.parametrize(
    "at, expected",
    [
        ("2016-09-30", "LEGIARTI000006437058"),
        ("2016-10-01", "LEGIARTI000032041559"),  # first day of validity
        ("2025-06-24", "LEGIARTI000032041559"),
        ("2025-06-25", "LEGIARTI000051786000"),  # end date is exclusive
        (None, "LEGIARTI000051786000"),  # today
    ],
)
def test_article_1242_boundaries(legi_store, at, expected):
    assert legi_store.article_at(CODE_CIVIL, "1242", at).id == expected


def test_article_not_found(legi_store):
    assert legi_store.article_at(CODE_CIVIL, "1240", "1700-01-01") is None
    assert legi_store.article_at(CODE_CIVIL, "99999", "2020-01-01") is None
    assert legi_store.article("LEGIARTI000000000000") is None


@pytest.mark.parametrize("bad", ["2020-02-30", "01/01/2020", "2020-1-1", 20200101])
def test_invalid_date_rejected(legi_store, bad):
    with pytest.raises(ValueError, match="Date invalide|day is out of range"):
        legi_store.article_at(CODE_CIVIL, "1240", bad)


def test_article_history(legi_store):
    versions = legi_store.article_history(CODE_CIVIL, "1242")
    assert [v.id for v in versions] == ["LEGIARTI000006437058", "LEGIARTI000032041559", "LEGIARTI000051786000"]
    assert [v.state for v in versions] == ["MODIFIE", "MODIFIE", "VIGUEUR"]
    assert versions[-1].valid_until is None


def test_sentinel_never_exposed_and_unknown_state(legi_store):
    art = legi_store.article("LEGIARTI000006272794")  # loi 70-1208, art. 1: etat NULL, both dates 2999-01-01
    assert (art.state, art.state_inferred, art.valid_from, art.valid_until) == (None, False, None, None)
    assert art.text_title == "Loi n° 70-1208 du 23 décembre 1970"


@pytest.mark.parametrize(
    "debut, fin, expected",
    [
        ("2000-01-01", SENTINEL, ("VIGUEUR", True, "2000-01-01", None)),
        ("2030-01-01", SENTINEL, ("VIGUEUR_DIFF", True, "2030-01-01", None)),
        ("2000-01-01", "2010-01-01", (None, False, "2000-01-01", "2010-01-01")),  # MODIFIE or ABROGE?
    ],
)
def test_state_inferred_from_dates(legi_store, debut, fin, expected):
    assert legi_store._validity(None, debut, fin) == expected


# Texts and table of contents

def test_text_at(legi_store):
    assert legi_store.text_at(CODE_CIVIL, "2020-01-01").title == "Code civil"
    assert legi_store.text_at(LOI_70_1208, "1990-01-01").id == "LEGITEXT000006068345"
    v = legi_store.text_at(LOI_70_1208, "2010-01-01")
    assert (v.id, v.state, v.valid_until, v.nature) == ("LEGITEXT000006068346", "ABROGE", "2022-02-16", "LOI")
    assert legi_store.text_at(LOI_70_1208, "2023-01-01") is None


def test_toc_first_level_at_date(legi_store):
    ids_2005 = [e.id for e in legi_store.toc(CODE_CIVIL, at="2005-01-01")]
    ids_2010 = [e.id for e in legi_store.toc(CODE_CIVIL, at="2010-01-01")]
    assert "LEGISCTA000006091447" in ids_2005  # 2004-06-01 → 2006-03-24
    assert "LEGISCTA000006091447" not in ids_2010
    livre3 = next(e for e in legi_store.toc(CODE_CIVIL, at="2020-01-01") if e.id == "LEGISCTA000006090271")
    assert (livre3.kind, livre3.title) == ("section", "Livre III : Des différentes manières dont on acquiert la propriété")


def test_toc_section_follows_versions(legi_store):
    toc_2020 = legi_store.toc(CODE_CIVIL, CHAPITRE_1ER, "2020-01-01")
    assert [e.num for e in toc_2020] == ["1240", "1241", "1242", "1243", "1244"]
    assert all(e.kind == "article" for e in toc_2020)
    assert toc_2020[2].id == "LEGIARTI000032041559"
    assert legi_store.toc(CODE_CIVIL, CHAPITRE_1ER, "2026-01-01")[2].id == "LEGIARTI000051786000"


def test_section_title_is_stripped(legi_store):
    entry = next(e for e in legi_store.toc(CODE_CIVIL, "LEGISCTA000032021486", "2020-01-01") if e.id == CHAPITRE_1ER)
    assert entry.title == "Chapitre Ier : La responsabilité extracontractuelle en général"


def test_toc_of_tnc_uses_the_version_in_force(legi_store):
    # Each version of the text repeats the first level: no duplicates, and articles 1-6 (2999 → 2999) are hidden.
    assert [e.id for e in legi_store.toc(LOI_70_1208, at="1990-01-01")] == ["LEGIARTI000006272796"]
    assert [e.id for e in legi_store.toc(LOI_70_1208, at="2010-01-01")] == ["LEGIARTI000006272797"]
    assert legi_store.toc(LOI_70_1208, at="2023-01-01") == []



def test_toc_tree_of_sections(legi_store):
    tree = legi_store.toc_tree(CODE_CIVIL, at="2020-01-01", articles=False)

    def walk(nodes):
        for n in nodes:
            yield n.entry
            yield from walk(n.children)

    entries = list(walk(tree))
    assert all(e.kind == "section" for e in entries)
    assert CHAPITRE_1ER in {e.id for e in entries}  # four levels down


def test_toc_tree_of_a_section(legi_store):
    (chapter,) = [n for n in legi_store.toc_tree(CODE_CIVIL, "LEGISCTA000032021486", "2020-01-01")
                  if n.entry.id == CHAPITRE_1ER]
    assert [n.entry.num for n in chapter.children] == ["1240", "1241", "1242", "1243", "1244"]
    assert all(n.children == () for n in chapter.children)


def test_articles_by_id(legi_store):
    found = legi_store.articles(["LEGIARTI000032041571", "LEGIARTI000000000000", "LEGIARTI000032041559"])
    assert set(found) == {"LEGIARTI000032041571", "LEGIARTI000032041559"}
    assert found["LEGIARTI000032041571"].num == "1240"
    assert found["LEGIARTI000032041571"].text_title == "Code civil"
    assert legi_store.articles([]) == {}


def test_codes(legi_store):
    codes = legi_store.codes()
    assert [(c.cid, c.title, c.nature, c.state) for c in codes] == [
        (CODE_CIVIL, "Code civil", "CODE", "VIGUEUR"),
        ("LEGITEXT000006072050", "Code du travail", "CODE", "VIGUEUR"),
        ("LEGITEXT000006071029", "Code pénal", "CODE", "ABROGE"),  # code pénal de 1810
        ("LEGITEXT000006070719", "Code pénal", "CODE", "VIGUEUR"),
    ]


def test_section_with_ancestors(legi_store):
    s = legi_store.section(CHAPITRE_1ER, "2020-01-01")
    assert (s.cid, s.num, s.title) == (CODE_CIVIL, "Chapitre Ier",
                                       "Chapitre Ier : La responsabilité extracontractuelle en général")
    assert (s.state, s.valid_from, s.valid_until) == ("VIGUEUR", "2016-10-01", None)
    assert [(a.id, a.num) for a in s.ancestors] == [
        ("LEGISCTA000006090271", "Livre III"), ("LEGISCTA000032040794", "Titre III"),
        ("LEGISCTA000032021486", "Sous-titre II"),
    ]
    assert s.ancestors[0].title == "Livre III : Des différentes manières dont on acquiert la propriété"


def test_section_at_date(legi_store):
    assert legi_store.section("LEGISCTA000006090271", "2020-01-01").ancestors == ()  # first level
    assert legi_store.section(CHAPITRE_1ER, "2010-01-01") is None  # created in 2016
    old = legi_store.section("LEGISCTA000006091447", "2005-01-01")
    assert (old.state, old.valid_until) == ("ABROGE", "2006-03-24")
    assert legi_store.section("LEGISCTA000006091447", "2010-01-01") is None
    assert legi_store.section("LEGISCTA000000000000") is None

# Links

def test_links_of_article_1240(legi_store):
    links = legi_store.links(ART_1240)
    by_key = {(l.direction, l.link_type, l.other_id): l for l in links}
    concordance = by_key[("source", "CONCORDANCE", "LEGIARTI000006438819")]
    assert (concordance.other_cid, concordance.other_title) == (CODE_CIVIL, "Code civil - art. 1382 (M)")
    assert by_key[("source", "CODIFICATION", None)].other_title == "Loi 1804-02-07"
    assert ("cible", "CITATION", "LEGIARTI000032043044") in by_key
    assert ("cible", "MODIFIE", "LEGIARTI000032006591") in by_key
    assert len(by_key) == len(links)  # deduplicated
    assert not any(l.link_type.endswith("_R") for l in links)
    assert [l.direction for l in links] == sorted(l.direction for l in links)[::-1]  # source first


def test_links_merge_both_files(legi_import, tmp_path):
    # The CONCORDANCE 1240 → 1382 also recorded in the file of art. 1382 (sens="cible"), as legi.py stores it.
    db_path = tmp_path / "legi.sqlite"
    shutil.copy(legi_import[0], db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO liens (src_id, dst_cid, dst_id, dst_titre, typelien, _reversed)"
            " VALUES (?, '', 'LEGIARTI000006438819', '', 'CONCORDE', 1)", (ART_1240,)
        )
    with LegiStore(db_path) as store:
        links = [l for l in store.links(ART_1240) if l.other_id == "LEGIARTI000006438819"]
        assert [(l.direction, l.link_type, l.other_cid) for l in links] == [("source", "CONCORDANCE", CODE_CIVIL)]
        incoming = [l for l in store.links("LEGIARTI000006438819") if l.other_id == ART_1240]
        assert [(l.direction, l.link_type) for l in incoming] == [("cible", "CONCORDANCE")]


def test_links_unknown_object(legi_store):
    assert legi_store.links("LEGIARTI000000000000") == []


# Full-text search

def test_search_articles(legi_store):
    hits = legi_store.search_articles("dommage autrui")
    hit = next(h for h in hits if h.id == ART_1240)
    assert (hit.cid, hit.num, hit.text_title, hit.state) == (CODE_CIVIL, "1240", "Code civil", "VIGUEUR")
    assert "**" in hit.excerpt


def test_search_articles_filters(legi_store):
    assert ART_1240 not in [h.id for h in legi_store.search_articles("dommage autrui", at="2010-01-01")]
    assert ART_1240 in [h.id for h in legi_store.search_articles("dommage autrui", at="2020-01-01")]
    assert legi_store.search_articles("dommage autrui", cid=LOI_70_1208) == []
    assert all(h.state == "MODIFIE" for h in legi_store.search_articles("responsabilite", state="MODIFIE"))


def test_search_limit_and_offset(legi_store):
    all_hits = legi_store.search_articles("responsabilite", limit=100)
    assert len(all_hits) >= 2
    assert legi_store.search_articles("responsabilite", limit=1, offset=1) == all_hits[1:2]


@pytest.mark.parametrize("query", ['dommage OR', 'NEAR(dommage', '"dommage', 'autrui*', "l'homme", 'a:b'])
def test_search_operators_are_plain_words(legi_store, query):
    legi_store.search_articles(query)  # never an FTS5 syntax error


def test_fts_query():
    assert fts_query('dommage  "fait de l\'homme" OR') == '"dommage" "fait de l\'homme" "OR"'
    with pytest.raises(ValueError):
        fts_query('  "" ')


def test_search_texts(legi_store):
    hits = legi_store.search_texts("civil")
    assert hits[0].cid == CODE_CIVIL
    assert hits[0].title == "Code civil"
    assert legi_store.search_texts("civil", nature="LOI") == []


def test_search_counts(legi_store):
    assert legi_store.search_articles_count("responsabilite") == len(legi_store.search_articles("responsabilite",
                                                                                                limit=100)) == 5
    assert legi_store.search_articles_count("responsabilite", cap=2) == 3  # capped: "2+"
    assert legi_store.search_articles_count("dommage autrui", at="2020-01-01") == len(
        legi_store.search_articles("dommage autrui", at="2020-01-01", limit=100))
    assert legi_store.search_articles_count("dommage autrui", cid=LOI_70_1208) == 0
    assert legi_store.search_texts_count("code") == len(legi_store.search_texts("code", limit=100)) == 4
    assert legi_store.search_texts_count("civil", nature="LOI") == 0
    with pytest.raises(ValueError):
        legi_store.search_texts_count('  "" ')


def test_document_count(legi_store):
    assert legi_store.document_count() == 10 and legi_store.document_label == "textes"


def test_search_without_index(legi_import):
    with LegiStore(legi_import[0]) as store:
        with pytest.raises(SearchUnavailable, match="absent"):
            store.search_articles_count("dommage")
        with pytest.raises(SearchUnavailable, match="absent"):
            store.search_articles("dommage")
        assert store.article(ART_1240) is not None  # reading still works


def test_search_refused_on_stale_index(legi_import, tmp_path):
    fts_path = tmp_path / "legi-fts.sqlite"
    shutil.copy(legi_import[1], fts_path)
    with sqlite3.connect(fts_path) as conn:
        conn.execute("UPDATE meta SET value = '20261108-140000' WHERE key = 'last_update'")
    with LegiStore(legi_import[0], fts_path) as store, pytest.raises(SearchUnavailable, match="relancer l'import"):
        store.search_texts("civil")


def test_search_refused_on_old_fts_version(legi_import, tmp_path):
    fts_path = tmp_path / "legi-fts.sqlite"
    shutil.copy(legi_import[1], fts_path)
    with sqlite3.connect(fts_path) as conn:
        conn.execute("UPDATE meta SET value = '1' WHERE key = 'fts_schema_version'")
    with LegiStore(legi_import[0], fts_path) as store, pytest.raises(SearchUnavailable, match="version inattendue"):
        store.search_articles("dommage")


# Search filters and sort orders (ADR 0012)

def ids(hits):
    return [h.id for h in hits]


def test_search_validity(legi_store):
    s = legi_store
    legacy = s.search_articles("loi", limit=100)
    assert ids(legacy) == ids(s.search_articles("loi", validity="all", limit=100))  # no `at`: every version
    assert {h.state for h in legacy} == {"ABROGE", "MODIFIE", "VIGUEUR"}
    assert {h.state for h in s.search_articles("loi", at="2000-01-01")} == {"MODIFIE"}  # `at`: in force then
    in_force = s.search_articles("loi", validity="in_force", limit=100)
    assert {h.state for h in in_force} == {"VIGUEUR"} and all(h.valid_until is None for h in in_force)
    assert ids(s.search_articles("loi", validity="in_force", at="2000-01-01")) == ids(
        s.search_articles("loi", at="2000-01-01"))
    repealed = s.search_articles("loi", validity="repealed", limit=100)
    assert ids(repealed) == ["LEGIARTI000006272797", "LEGIARTI000006645952"]
    assert {h.state for h in repealed} == {"ABROGE"} and all(h.valid_until for h in repealed)  # no MODIFIE
    assert s.search_articles("loi", validity="repealed", at="2000-01-01") == []  # not ended yet
    assert len(legacy) == len(s.search_articles("loi", validity="all", limit=100)) > len(in_force) + len(repealed)
    assert [(h.id, h.state) for h in s.search_texts("loi", validity="repealed")] == [
        ("LEGITEXT000006068346", "ABROGE"), ("LEGITEXT000005621204", "ABROGE")]
    assert [h.state for h in s.search_texts("loi", validity="in_force")] == ["VIGUEUR"]
    assert len(s.search_texts("loi", validity="all")) == 4 == len(s.search_texts("loi"))
    assert s.search_articles_count("loi", validity="repealed") == 2
    assert s.search_texts_count("loi", validity="in_force") == 1
    assert s.search_texts_count("loi", validity="all") == 4


def test_search_nature_and_period(legi_store):
    s = legi_store
    assert ids(s.search_articles("responsabilite", nature="LOI", validity="all")) == []
    by_nature = [ids(s.search_articles("responsabilite", nature=n, validity="all")) for n in ("CODE", "CONSTITUTION")]
    both = sorted(by_nature[0] + by_nature[1])
    assert all(by_nature) and both == sorted(ids(s.search_articles("responsabilite", validity="all")))
    assert s.search_articles_count("responsabilite", nature="LOI", validity="all") == 0
    # Articles: date the version came into force; texts: date of the text.
    got = s.search_articles("responsabilite", validity="all", date_from="1990-01-01", date_to="2016-10-01")
    assert sorted(h.valid_from for h in got) == ["1995-08-05", "2009-03-01", "2016-10-01"]
    assert s.search_articles_count("responsabilite", validity="all", date_from="2016-10-02") == 1
    assert ids(s.search_texts("loi", validity="all", date_from="1990-01-01", date_to="2000-01-01")) == [
        "LEGITEXT000005621204"]
    assert s.search_texts_count("loi", validity="all", date_to="1970-12-31") == 2


def test_search_sort(legi_store):
    s = legi_store
    asc = [h.valid_from for h in s.search_articles("responsabilite", validity="all", sort="date_asc")]
    assert asc == sorted(asc) and len(asc) == 5
    desc = [h.valid_from for h in s.search_articles("responsabilite", validity="all", sort="date_desc")]
    assert desc == asc[::-1]
    assert ids(s.search_articles("loi", sort="relevance")) == ids(s.search_articles("loi"))
    # Texts by date of the text: the two texts of 1970 first (ties by relevance), then 1996, then 2023.
    assert ids(s.search_texts("loi", validity="all", sort="date_asc"))[2:] == [
        "LEGITEXT000005621204", "LEGITEXT000047817427"]
    assert ids(s.search_texts("loi", validity="all", sort="date_desc"))[:2] == [
        "LEGITEXT000047817427", "LEGITEXT000005621204"]


@pytest.mark.parametrize("call", [
    lambda s: s.search_articles("loi", validity="vigueur"),
    lambda s: s.search_texts("loi", validity="x"),
    lambda s: s.search_articles("loi", sort="nature"),
    lambda s: s.search_texts("loi", sort="x"),
    lambda s: s.search_articles("loi", date_from="hier"),
    lambda s: s.search_texts("loi", date_to="2026-02-31"),
    lambda s: s.search_articles_count("loi", date_from="2026-1-1"),
])
def test_search_invalid_filters(legi_store, call):
    with pytest.raises(ValueError):
        call(legi_store)


def test_natures(legi_store):
    assert legi_store.natures() == [("CODE", 4), ("DECRET", 2), ("LOI", 2), ("ARRETE", 1), ("CONSTITUTION", 1)]
    assert legi_store.natures() is legi_store.natures()  # computed once


# Isolation of legi.py's schema (ADR 0004)

def test_legi_schema_confined():
    package = Path(__file__).parent.parent / "legiclone"
    allowed = {package / "store" / "legi.py", package / "importers" / "legi.py",
               # cass.sqlite, jade.sqlite and jorf.sqlite have their own tables (`sommaires`, `liens`, `textes`…),
               # unrelated to legi.py's.
               package / "store" / "cass.py", package / "importers" / "cass.py",
               package / "store" / "jade.py", package / "importers" / "jade.py",
               package / "store" / "jorf.py", package / "importers" / "jorf.py"}
    pattern = re.compile(
        r"\b(FROM|JOIN)\s+(articles|sections|textes\w*|sommaires|liens)\b|\b_reversed\b|^\s*(import|from)\s+legi\b",
        re.MULTILINE,
    )
    offenders = [str(p) for p in package.rglob("*.py") if p not in allowed and pattern.search(p.read_text())]
    assert offenders == []
