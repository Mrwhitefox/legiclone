"""JORF through the core, the REST API, the MCP server and the web pages (étape 6, ADR 0009)."""

import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_constit import REMOTE
from test_mcp import session

from legiclone.store import Library
from legiclone.store.jorf import JorfStore

SOURCE = "DILA, fonds JORF (open data Légifrance), corpus du 2026-11-29"
WEB_SOURCE = "DILA, fonds JORF (open data Légifrance), corpus du 29/11/2026"  # dates JJ/MM/AAAA on web pages
ARCOM = "JORFTEXT000055160377"  # décision 2026-CF-06, NOR RCAR2631668S, deux sections « Annexe »
ARCOM_ANNEXE = "JORFSCTA000055160392"
ARCOM_ANNEXE_ART = "JORFARTI000055160394"
LOI_1985 = "JORFTEXT000000878230"  # loi 85-1403, 77 articles, version LEGI LEGITEXT000006068883, liens
DECRET_2023 = "JORFTEXT000048424521"  # versions LEGI de ses articles (LEGIARTI000048425501…)
DECRET_2023_ART = "JORFARTI000048424522"
NOTICE = "JORFTEXT000055160117"  # seul texte de la fixture avec une notice
JO_2026 = "JORFCONT000055160035"  # JORF n°0279 du 29 novembre 2026
JOCE = "JORFCONT000000001679"  # sans date
ABSENT_TEXT = "JORFTEXT000000000001"
# What only a versioned text (LEGI) shows: never on a JORF page without LEGI (ADR 0009).
VERSIONED = re.compile(r"[Ee]n vigueur|[Aa]brogé|[Éé]tat inconnu|sans date de fin")


# Core

@pytest.fixture(scope="module")
def store(jorf_import):
    with JorfStore(jorf_import[0], jorf_import[1]) as s:
        yield s


def test_library_opens_jorf(jorf_import, legi_import):
    with Library.from_paths({"legi": legi_import[:2], "jorf": jorf_import[:2]}) as lib:
        assert [c.key for c in lib.corpora()] == ["legi", "jorf"]
        assert lib.get("JORF").kind == "published" and lib.get("jorf").legi is lib.get("legi")
    with Library.from_paths({"jorf": jorf_import[:2]}) as lib:
        assert lib.get("jorf").legi is None


def test_document(store):
    d = store.document(ARCOM)
    assert (d.fonds, d.kind, d.nature, d.date, d.corpus_date) == ("JORF", "texte", "DECISION", "2026-11-29", "2026-11-29")
    assert d.title.startswith("Décision n° 2026-CF-06 du 9 novembre 2026 autorisant")
    d = store.document(DECRET_2023_ART)
    assert (d.kind, d.date) == ("article", "2023-11-19") and d.title.endswith(", article 1")
    assert (store.document(JO_2026).kind, store.document(JO_2026).date) == ("journal", "2026-11-29")
    assert store.document(ABSENT_TEXT) is None and store.document("LEGITEXT000006070721") is None


def test_text(store):
    t = store.text(ARCOM)
    assert (t.nature, t.num, t.nor, t.signature_date, t.publication_date) == (
        "DECISION", "2026-CF-06", "RCAR2631668S", "2026-11-09", "2026-11-29")
    assert (t.journal_id, t.journal_title) == (JO_2026, "JORF n°0279 du 29 novembre 2026")
    assert t.visas.startswith("L'ARCOM Clermont-Ferrand,\nVu l'article") and "S. BADER-KOZA" in t.signatories
    assert "<" not in t.visas and t.notice == "" and t.legi == ()
    assert not hasattr(t, "state") and not hasattr(t, "valid_from")
    assert store.text(NOTICE).notice
    assert store.text(ABSENT_TEXT) is None


def test_toc_and_articles(store):
    tree = store.toc_tree(ARCOM)
    assert [n.entry.kind for n in tree] == ["article"] * 7 + ["section"] * 2
    assert [n.entry.num for n in tree[:3]] == [None, "1", "2"]
    assert [(c.entry.id, c.entry.parent) for c in tree[7].children] == [(ARCOM_ANNEXE_ART, ARCOM_ANNEXE)]
    assert store.article_ids(ARCOM)[-2:] == [ARCOM_ANNEXE_ART, "JORFARTI000055160395"]
    assert store.article_ids(ARCOM, ARCOM_ANNEXE) == [ARCOM_ANNEXE_ART]
    assert len(store.article_ids(LOI_1985)) == 77
    a = store.article(ARCOM_ANNEXE_ART)
    assert (a.cid, a.section_id, a.publication_date) == (ARCOM, ARCOM_ANNEXE, "2026-11-29")
    assert a.text.startswith("ANNEXE I (*)\nNom du service : Sancy FM.")
    assert [x.id for x in store.text_articles(ARCOM, limit=2, offset=1)] == store.article_ids(ARCOM)[1:3]
    s = store.section(ARCOM_ANNEXE)
    assert (s.cid, s.title, s.ancestors) == (ARCOM, "Annexe", ())
    assert store.article("JORFARTI000000000001") is None and store.section("JORFSCTA000000000001") is None


def test_legi_versions_without_legi(store):
    v, = store.text(LOI_1985).legi
    assert (v.id, v.num, v.in_legi, v.state, v.valid_from, v.legi_corpus_date) == (
        "LEGITEXT000006068883", "85-1403", False, None, None, None)
    assert store.article(DECRET_2023_ART).legi[0].id == "LEGIARTI000048425501"


def test_legi_versions_read_in_legi(jorf_import):
    """State and validity come from the LEGI store, never from the JORF XML (ADR 0009)."""
    legi_text = SimpleNamespace(cid=LOI_1985, num="85-1403", state="VIGUEUR", state_inferred=False,
                                valid_from="1986-01-01", valid_until=None)
    legi = SimpleNamespace(corpus=SimpleNamespace(corpus_date="2026-11-08"),
                           text_version=lambda i: legi_text if i == "LEGITEXT000006068883" else None,
                           article=lambda i: None)
    with JorfStore(*jorf_import[:2]) as s:
        s.legi = legi
        v, = s.text(LOI_1985).legi
        assert (v.cid, v.in_legi, v.state, v.valid_from, v.legi_corpus_date) == (
            LOI_1985, True, "VIGUEUR", "1986-01-01", "2026-11-08")
        assert not s.article(DECRET_2023_ART).legi[0].in_legi


def test_find_texts(store):
    assert [h.id for h in store.find_texts(nor="rcar2631668s")] == [ARCOM]
    assert [h.id for h in store.find_texts(num="85-1403")] == [LOI_1985]
    hits = store.find_texts(nature="DECISION", date="2026-11-29")
    assert ARCOM in [h.id for h in hits] and all(h.nature == "DECISION" for h in hits)
    recent = store.find_texts(limit=100)
    assert recent[0].publication_date == "2026-11-29" and len(recent) == 58
    assert recent[-1].publication_date is None  # unknown dates last
    assert store.find_texts(nor="X") == []
    assert {"ARRETE", "DECRET", "LOI"} <= set(store.natures())


def test_journals(store):
    j = store.journal(JO_2026)
    assert (j.title, j.num, j.date) == ("JORF n°0279 du 29 novembre 2026", "0279", "2026-11-29")
    assert len(j.entries) == 70 and j.entries[0].text_id is None and j.entries[0].level == 1
    texts = [e for e in j.entries if e.text_id]
    assert len(texts) == 43 and any(e.in_fonds for e in texts) and texts[0].parent_position is not None
    assert [x.id for x in store.journals()] == [JO_2026, "JORFCONT000048424516", JOCE]
    assert [x.id for x in store.journals("2023-11-19")] == ["JORFCONT000048424516"]
    assert store.journal("JORFCONT000000000002") is None


def test_links(store):
    links = store.links(LOI_1985)
    assert links and links[0].direction == "source"
    assert any(l.other_id == "JORFTEXT000000700130" and l.link_type == "ABROGE" for l in links)


def test_search(store):
    hits = store.search_texts("radio temporaire")
    assert hits[0].id == ARCOM and "**" in hits[0].excerpt
    assert store.search_texts("radio temporaire", nature="LOI") == []
    hits = store.search_articles("Sancy FM")
    assert hits[0].id == ARCOM_ANNEXE_ART and hits[0].text_title.startswith("Décision n° 2026-CF-06")
    assert store.search_articles("Sancy", cid=LOI_1985) == []


def test_search_counts(store):
    assert store.search_texts_count("radio temporaire") == 1
    assert store.search_texts_count("radio temporaire", nature="LOI") == 0
    assert store.search_articles_count("Sancy FM") == len(store.search_articles("Sancy FM", limit=100)) == 3
    assert store.search_articles_count("Sancy FM", cap=1) == 2
    assert store.search_articles_count("Sancy", cid=LOI_1985) == 0
    with pytest.raises(ValueError):
        store.search_texts_count(" ")


def test_search_filters_and_sort(store):
    everything = store.search_texts("loi", limit=100)
    dates = {h.id: h.publication_date for h in everything}
    assert dates[LOI_1985] == "1985-12-31" and dates["JORFTEXT000000879325"] == "1917-03-16"
    asc = store.search_texts("loi", sort="date_asc", limit=100)
    assert [h.publication_date for h in asc] == sorted(dates.values()) and asc[0].id == "JORFTEXT000000879325"
    desc = store.search_texts("loi", sort="date_desc", limit=100)
    assert [h.publication_date for h in desc] == [h.publication_date for h in asc][::-1]
    assert [h.id for h in store.search_texts("loi", date_from="1980-01-01", date_to="1990-01-01")] == [LOI_1985]
    assert store.search_texts_count("loi", date_to="1990-01-01") == 2
    assert store.search_texts_count("loi", date_from="1990-01-01") == len(everything) - 2
    arts = store.search_articles("loi", sort="date_asc", limit=100)
    assert [h.publication_date for h in arts] == sorted(h.publication_date for h in arts)
    assert [h.id for h in store.search_articles("loi", date_from="2026-11-29")] != []
    assert store.search_articles("loi", date_to="2000-01-01", limit=100) == [
        h for h in arts if h.publication_date <= "2000-01-01"]
    assert store.search_articles_count("loi", date_from="2026-11-29") == len(
        store.search_articles("loi", date_from="2026-11-29", limit=100))
    for bad in ({"sort": "x"}, {"date_from": "2026-13-01"}):
        with pytest.raises(ValueError):
            store.search_texts("loi", **bad)


def test_document_count(store):
    assert store.document_count() == 58 and store.document_label == "textes"


def test_search_unavailable(jorf_import):
    from legiclone.store.legi import SearchUnavailable

    with JorfStore(jorf_import[0]) as s:
        assert not s.search_available
        with pytest.raises(SearchUnavailable):
            s.search_texts("radio")
        with pytest.raises(SearchUnavailable):
            s.search_articles_count("radio")


# REST API

@pytest.fixture(scope="module")
def client(make_full_app):
    with TestClient(make_full_app(jorf=True)) as c:
        yield c


def get(client, url, status=200, **params):
    r = client.get(url, params=params)
    assert r.status_code == status, r.text
    body = r.json()
    assert (body["fonds"], body["source"], body["corpus_date"]) == ("JORF", SOURCE, "2026-11-29")
    return body["data"] if status == 200 else body["error"]


def test_api_corpus_and_text(client):
    assert ("JORF", "2026-11-29") in [(c["fonds"], c["corpus_date"]) for c in client.get("/api/corpus").json()["data"]]
    assert get(client, "/api/jorf/corpus")["search_available"]
    t = get(client, f"/api/jorf/texts/{ARCOM}")
    assert (t["id"], t["nor"], t["publication_date"]) == (ARCOM, "RCAR2631668S", "2026-11-29")
    assert "state" not in t and "valid_from" not in t
    assert get(client, f"/api/jorf/texts/{LOI_1985}")["legi"][0]["in_legi"] is False
    assert get(client, f"/api/jorf/texts/{ABSENT_TEXT}", 404) == "Texte introuvable."
    assert get(client, f"/api/jorf/documents/{ARCOM}")["date"] == "2026-11-29"


def test_api_toc_articles_lists(client):
    toc = get(client, f"/api/jorf/texts/{ARCOM}/toc")
    assert len(toc) == 9 and toc[-1]["kind"] == "section"
    assert [e["id"] for e in get(client, f"/api/jorf/texts/{ARCOM}/toc", parent=ARCOM_ANNEXE)] == [ARCOM_ANNEXE_ART]
    arts = get(client, f"/api/jorf/texts/{ARCOM}/articles", section=ARCOM_ANNEXE)
    assert [a["id"] for a in arts] == [ARCOM_ANNEXE_ART] and "Sancy FM" in arts[0]["text"]
    assert get(client, f"/api/jorf/articles/{ARCOM_ANNEXE_ART}")["section_id"] == ARCOM_ANNEXE
    assert get(client, f"/api/jorf/sections/{ARCOM_ANNEXE}")["title"] == "Annexe"
    assert [h["id"] for h in get(client, "/api/jorf/texts", nor="RCAR2631668S")] == [ARCOM]
    assert get(client, "/api/jorf/texts", date="29/11/2026", status=422)
    assert get(client, f"/api/jorf/links/{LOI_1985}")
    assert [j["id"] for j in get(client, "/api/jorf/journals", date="2026-11-29")] == [JO_2026]
    assert len(get(client, f"/api/jorf/journals/{JO_2026}")["entries"]) == 70
    assert get(client, "/api/jorf/search/texts", q="radio temporaire")[0]["id"] == ARCOM
    assert get(client, "/api/jorf/search/articles", q="Sancy FM")[0]["id"] == ARCOM_ANNEXE_ART


# MCP

def call(make_full_app, tool, error=False, **args):
    r = session(lambda: make_full_app(jorf=True), lambda c: c.call_tool(tool, args))
    assert r.is_error == error, r.content
    if error:
        return r.content[0].text
    body = r.structured_content
    assert (body["fonds"], body["source"], body["corpus_date"]) == ("JORF", SOURCE, "2026-11-29")
    return body["data"]


def test_mcp_instructions(make_full_app):
    async def instructions(client):
        return client.instructions
    text = session(lambda: make_full_app(jorf=True), instructions)
    assert "Fonds JORF" in text and "ni état ni dates de vigueur" in text and "legi_corpus_date" in text


def test_mcp_jorf_tools(make_full_app):
    t = call(make_full_app, "get_jorf_text", text_id=ARCOM)
    assert (t["nor"], t["publication_date"]) == ("RCAR2631668S", "2026-11-29")
    assert SOURCE in call(make_full_app, "get_jorf_text", error=True, text_id=ABSENT_TEXT)
    toc = call(make_full_app, "get_jorf_toc", text_id=ARCOM)
    assert [e["id"] for e in toc[-3:]] == [ARCOM_ANNEXE_ART, "JORFSCTA000055160393", "JORFARTI000055160395"]
    arts = call(make_full_app, "get_jorf_text_articles", text_id=ARCOM, limit=2)
    assert len(arts) == 2 and arts[1]["num"] == "1"
    assert call(make_full_app, "get_jorf_article", article_id=ARCOM_ANNEXE_ART)["cid"] == ARCOM
    assert [h["id"] for h in call(make_full_app, "find_jorf_texts", nor="RCAR2631668S")] == [ARCOM]
    assert [j["id"] for j in call(make_full_app, "get_journal")] == [JO_2026]
    assert len(call(make_full_app, "get_journal", journal_id=JO_2026)[0]["entries"]) == 70
    assert SOURCE in call(make_full_app, "get_journal", error=True, journal_id="JORFCONT000000000002")
    assert call(make_full_app, "get_jorf_links", text_id=LOI_1985)
    assert call(make_full_app, "search_jorf_texts", query="radio temporaire")[0]["id"] == ARCOM
    assert call(make_full_app, "search_jorf_articles", query="Sancy FM")[0]["id"] == ARCOM_ANNEXE_ART


def test_api_mcp_search_filters(client, make_full_app):
    texts, articles = "/api/jorf/search/texts", "/api/jorf/search/articles"
    got = get(client, texts, q="loi", date_to="1990-01-01", sort="date_desc")
    assert [h["id"] for h in got] == [LOI_1985, "JORFTEXT000000879325"]
    assert [h["publication_date"] for h in get(client, articles, q="loi", sort="date_asc", date_to="2000-01-01")] == sorted(
        h["publication_date"] for h in get(client, articles, q="loi", date_to="2000-01-01"))
    assert get(client, articles, q="loi", date_from="2026-11-29")
    for params in ({"sort": "x"}, {"date_from": "hier"}, {"date_to": "2026-02-31"}):
        assert get(client, texts, 422, q="loi", **params)
    got = call(make_full_app, "search_jorf_texts", query="loi", date_to="1990-01-01", sort="date_asc")
    assert [h["id"] for h in got] == ["JORFTEXT000000879325", LOI_1985]
    assert call(make_full_app, "search_jorf_articles", query="loi", date_from="2026-11-29", sort="date_desc")
    assert "Paramètre invalide (sort" in call(make_full_app, "search_jorf_texts", error=True, query="loi", sort="x")
    assert "Date de fin invalide" in call(make_full_app, "search_jorf_articles", error=True, query="loi",
                                          date_to="2026-02-31")


# Web

def page(client, url, status=200, **params):
    r = client.get(url, params=params)
    assert r.status_code == status, r.text
    assert r.headers["content-type"].startswith("text/html")
    assert WEB_SOURCE in r.text
    assert not REMOTE.search(r.text), REMOTE.search(r.text)
    return r.text


def test_web_text_page(client):
    html = page(client, f"/jorf/textes/{ARCOM}")
    assert "<h1>Décision n°2026-CF-06 du 9 novembre 2026</h1>" in html and '<dd><code class="id">RCAR2631668S</code>' in html
    assert f'href="/jorf/jo/{JO_2026}"' in html and "Sancy FM" in html and "S. BADER-KOZA" in html
    assert f'href="/jorf/textes/{ARCOM}?section={ARCOM_ANNEXE}"' in html
    assert not VERSIONED.search(html), VERSIONED.search(html)
    html = page(client, f"/jorf/textes/{ARCOM}", section=ARCOM_ANNEXE)
    assert "Sancy FM" in html and "L&#39;ARCOM Clermont-Ferrand" not in html
    page(client, f"/jorf/textes/{ARCOM}", 404, section="JORFSCTA000000000001")
    page(client, f"/jorf/textes/{ABSENT_TEXT}", 404)


def test_web_links_and_legi_versions(client):
    html = page(client, f"/jorf/textes/{LOI_1985}")
    assert "<h2>Liens</h2>" in html and "LEGITEXT000006068883" in html and "absente du fonds LEGI chargé" in html
    assert 'href="/legi/' not in html  # neither the versions nor the link targets are in the LEGI fixture
    assert not VERSIONED.search(html), VERSIONED.search(html)


def test_web_article_and_journal(client):
    html = page(client, f"/jorf/articles/{ARCOM_ANNEXE_ART}")
    assert f'href="/jorf/textes/{ARCOM}?section={ARCOM_ANNEXE}"' in html and "Sancy FM" in html
    assert not VERSIONED.search(html)
    html = page(client, f"/jorf/jo/{JO_2026}")
    assert "<h1>JORF n°0279 du 29 novembre 2026</h1>" in html and f'href="/jorf/textes/{ARCOM}"' in html
    assert "Textes généraux" in html
    assert "absent du fonds chargé" in page(client, "/jorf/jo/JORFCONT000048424516")
    assert "<dd>date inconnue</dd>" in page(client, f"/jorf/jo/{JOCE}")
    page(client, "/jorf/jo/JORFCONT000000000002", 404)
    assert JO_2026 in page(client, "/jorf/jo", date="2026-11-29")


def test_web_home_and_find(client):
    html = page(client, "/jorf")
    assert "Derniers numéros du Journal officiel" in html and f"/jorf/jo/{JO_2026}" in html
    assert '<option>DECISION</option>' in html
    r = client.get("/jorf", params={"nor": "RCAR2631668S"}, follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (302, f"/jorf/textes/{ARCOM}")
    html = page(client, "/jorf", nature="DECISION", date="2026-11-29")
    assert ARCOM in html and "Textes trouvés" in html and "Derniers numéros" not in html
    page(client, "/jorf", 422, date="hier")


def test_web_search_and_site_home(client):
    html = page(client, "/recherche", q="radio temporaire", type="jorf-textes")
    assert f"/jorf/textes/{ARCOM}" in html and "<mark>" in html
    html = page(client, "/recherche", q="Sancy FM", type="jorf-articles")
    assert f"/jorf/articles/{ARCOM_ANNEXE_ART}" in html and 'name="date"' not in html  # no validity date
    html = client.get("/").text
    assert '<a href="/jorf">Journal officiel (JORF)</a>' in html and "Corpus du 29/11/2026" in html
    assert "Textes et numéros du JO →" in html and '<ul class="latest">' not in html
    html = page(client, "/recherche", q="radio temporaire")
    assert 'type=jorf-articles"' in html and f"/jorf/textes/{ARCOM}" in html


def test_web_without_jorf(make_full_app):
    with TestClient(make_full_app()) as c:
        assert c.get("/jorf").status_code == 404
        assert 'href="/jorf"' not in c.get("/").text
