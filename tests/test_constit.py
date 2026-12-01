"""CONSTIT through the core, the REST API, the MCP server and the web pages (step 5.2)."""

import re

import pytest
from fastapi.testclient import TestClient
from test_mcp import session

from legiclone.store import Library
from legiclone.store.constit import ConstitStore

SOURCE = "DILA, fonds CONSTIT (open data Légifrance), corpus du 2026-11-23"
WEB_SOURCE = "DILA, fonds CONSTIT (open data Légifrance), corpus du 23/11/2026"  # dates JJ/MM/AAAA on web pages
LEGI_SOURCE = "DILA, fonds LEGI (open data Légifrance), corpus du 2026-11-16"
LEGI_WEB_SOURCE = "DILA, fonds LEGI (open data Légifrance), corpus du 16/11/2026"
DC_71_44 = "CONSTEXT000017665605"
QPC_2010_1 = "CONSTEXT000022480064"
AUTR_61_1 = "CONSTEXT000017665181"
AR16_61_1 = "CONSTEXT000017665059"
AN_93_1205 = "CONSTEXT000017667675"
DELTA_QPC = "CONSTEXT000055127817"  # 2026-1228 QPC, 2026-10-22
REMOTE = re.compile(r"https?://|//[a-z0-9.-]+\.[a-z]{2,}/", re.IGNORECASE)


# Core

@pytest.fixture
def store(constit_import):
    with ConstitStore(constit_import[0], constit_import[1]) as s:
        yield s


def test_library_opens_constit(constit_import, legi_import):
    with Library.from_paths({"legi": (legi_import[0], None), "constit": (constit_import[0], None)}) as lib:
        assert [c.key for c in lib.corpora()] == ["legi", "constit"]
        assert lib.get("CONSTIT").kind == "decisions" and lib.get("legi").kind == "texts"


def test_document(store):
    doc = store.document(DC_71_44)
    assert (doc.fonds, doc.id, doc.kind, doc.nature, doc.date, doc.corpus_date) == (
        "CONSTIT", DC_71_44, "decision", "DC", "1971-07-16", "2026-11-23")
    assert store.document("CONSTEXT000000000000") is None


def test_decision(store):
    d = store.decision(DC_71_44)
    assert (d.number, d.nature, d.date, d.court) == ("71-44", "DC", "1971-07-16", "Conseil constitutionnel")
    assert (d.law_number, d.law_date) == ("71-604", "1971-07-20")
    assert "<br" not in d.text and "association" in d.text.lower()
    assert d.referrals
    assert not hasattr(d, "state") and not hasattr(d, "valid_from")


@pytest.mark.parametrize("number, nature, expected", [
    ("71-44", None, [DC_71_44]),
    ("71-44 DC", None, [DC_71_44]),          # nature typed after the number
    ("71-44  dc", None, [DC_71_44]),
    ("2010-1", "QPC", [QPC_2010_1]),
    ("61-1", None, [AUTR_61_1, AR16_61_1]),  # same number, two natures, most recent first
    ("61-1", "AR16", [AR16_61_1]),
    ("93-1205", None, [AN_93_1205]),         # "93-1205 et autres"
    ("2010", None, []),                       # never a partial number
    ("71-4", None, []),
])
def test_decisions_by_number(store, number, nature, expected):
    assert [h.id for h in store.decisions_by_number(number, nature)] == expected


def test_same_number_and_nature_two_decisions(store):
    assert len(store.decisions_by_number("2022-5813 AN /", "QPC")) == 2


def test_recent(store):
    hits = store.recent(limit=3)
    assert [h.date for h in hits] == sorted((h.date for h in hits), reverse=True)
    assert hits[0].date >= "2026-11-01"
    assert all(h.nature == "DC" for h in store.recent("DC"))
    assert dict(store.natures())["QPC"] == 3 + 6


def test_search(store):
    hits = store.search("liberté d'association")
    assert hits[0].id == DC_71_44 and "**" in hits[0].excerpt
    filtered = store.search("liberte association", nature="QPC")
    assert filtered and {h.nature for h in filtered} == {"QPC"}  # accents ignored, nature filter


def test_search_filters_and_sort(store):
    assert store.facets() == {"court": [], "formation": []}
    for bad in ({"court": "Conseil constitutionnel"}, {"formation": "x"}):
        with pytest.raises(ValueError, match="sans objet"):
            store.search("association", **bad)
        with pytest.raises(ValueError, match="sans objet"):
            store.search_count("association", **bad)
    asc = store.search("association", sort="date_asc", limit=100)
    assert [h.date for h in asc] == sorted(h.date for h in asc) and len(asc) > 1
    assert [h.id for h in store.search("association", sort="date_desc", limit=100)] == [h.id for h in asc][::-1]
    assert [h.id for h in store.search("association", date_from="1971-07-16", date_to="1971-07-16")] == [DC_71_44]
    assert store.search_count("association", date_from="1971-07-17") == len([h for h in asc if h.date > "1971-07-16"])


def test_search_count_document_count(store):
    assert store.search_count("liberte association") == len(store.search("liberte association", limit=100)) == 2
    assert store.search_count("liberte association", nature="QPC") == len(
        store.search("liberte association", nature="QPC", limit=100))
    assert store.search_count("liberte association", cap=1) == 2
    with pytest.raises(ValueError):
        store.search_count('""')
    assert store.document_count() == 21 and store.document_label == "décisions"


def test_search_unavailable(constit_import):
    from legiclone.store.legi import SearchUnavailable

    with ConstitStore(constit_import[0]) as s:
        assert not s.search_available
        with pytest.raises(SearchUnavailable):
            s.search("association")


# REST API

@pytest.fixture(scope="module")
def client(make_full_app):
    with TestClient(make_full_app()) as c:
        yield c


def get(client, url, status=200, **params):
    r = client.get(url, params=params)
    assert r.status_code == status, r.text
    body = r.json()
    assert (body["fonds"], body["source"], body["corpus_date"]) == ("CONSTIT", SOURCE, "2026-11-23")
    return body["data"] if status == 200 else body["error"]


def test_api_corpora(client):
    data = client.get("/api/corpus").json()["data"]
    assert [(c["fonds"], c["corpus_date"]) for c in data] == [("LEGI", "2026-11-16"), ("CONSTIT", "2026-11-23")]
    assert get(client, "/api/constit/corpus")["search_available"]


def test_api_decision(client):
    d = get(client, f"/api/constit/decisions/{DC_71_44}")
    assert (d["id"], d["number"], d["nature"], d["date"]) == (DC_71_44, "71-44", "DC", "1971-07-16")
    assert "state" not in d and "valid_from" not in d
    assert get(client, "/api/constit/decisions/CONSTEXT000000000000", 404) == "Décision introuvable."


def test_api_document(client):
    doc = get(client, f"/api/constit/documents/{QPC_2010_1}")
    assert (doc["kind"], doc["date"]) == ("decision", "2010-05-28")


def test_api_decisions_by_number_and_recent(client):
    assert [h["id"] for h in get(client, "/api/constit/decisions", numero="61-1")] == [AUTR_61_1, AR16_61_1]
    recent = get(client, "/api/constit/decisions", nature="QPC", limit=2)
    assert recent[0]["id"] in {"CONSTEXT000055127821", "CONSTEXT000055127822"}
    assert len(recent) == 2


def test_api_search(client):
    hits = get(client, "/api/constit/search", q="liberté d'association")
    assert hits[0]["id"] == DC_71_44
    assert "Recherche vide" in get(client, "/api/constit/search", 422, q='""')


def test_api_search_filters(client):
    asc = get(client, "/api/constit/search", q="association", sort="date_asc")
    assert [h["date"] for h in asc] == sorted(h["date"] for h in asc)
    assert [h["id"] for h in get(client, "/api/constit/search", q="association", date_from="1971-07-16",
                                 date_to="1971-07-16")] == [DC_71_44]
    assert "sans objet" in get(client, "/api/constit/search", 422, q="association", court="Conseil constitutionnel")
    assert "Paramètre invalide (sort" in get(client, "/api/constit/search", 422, q="association", sort="nature")


def test_api_legi_unchanged(client):
    assert client.get("/api/legi/corpus").json()["corpus_date"] == "2026-11-16"


# MCP

def call(make_full_app, tool, error=False, **args):
    r = session(make_full_app, lambda c: c.call_tool(tool, args))
    assert r.is_error == error, r.content
    if error:
        return r.content[0].text
    body = r.structured_content
    assert (body["fonds"], body["source"], body["corpus_date"]) == ("CONSTIT", SOURCE, "2026-11-23")
    return body["data"]


def test_mcp_tools_and_instructions(make_full_app):
    async def list_tools(client):
        return {t.name for t in (await client.list_tools()).tools}, client.instructions
    tools, instructions = session(make_full_app, list_tools)
    assert {"get_decision", "find_decisions", "search_decisions", "list_decision_filters", "get_article_at"} <= tools
    assert "CONSTIT" in instructions and "ni état ni dates de vigueur" in instructions


def test_mcp_get_decision(make_full_app):
    d = call(make_full_app, "get_decision", fonds="constit", decision_id=QPC_2010_1)
    assert (d["number"], d["nature"], d["date"]) == ("2010-1", "QPC", "2010-05-28")
    assert SOURCE in call(make_full_app, "get_decision", error=True, fonds="constit", decision_id="X")
    message = call(make_full_app, "get_decision", error=True, fonds="legi", decision_id="X")
    assert "Pas de fonds de décisions LEGI" in message and SOURCE in message and LEGI_SOURCE in message


def test_mcp_find_and_search(make_full_app):
    hits = call(make_full_app, "find_decisions", fonds="CONSTIT", number="2022-5813 AN /", nature="QPC")
    assert len(hits) == 2
    hits = call(make_full_app, "search_decisions", fonds="constit", query="association", limit=5)
    assert DC_71_44 in [h["id"] for h in hits]


def test_mcp_search_filters(make_full_app):
    hits = call(make_full_app, "search_decisions", fonds="constit", query="association", date_to="1971-12-31",
                sort="date_desc")
    assert hits[0]["id"] == DC_71_44 and all(h["date"] <= "1971-12-31" for h in hits)
    assert "sans objet" in call(make_full_app, "search_decisions", error=True, fonds="constit", query="association",
                                formation="x")
    assert "Date de début invalide" in call(make_full_app, "search_decisions", error=True, fonds="constit",
                                            query="association", date_from="2026-02-31")


def test_mcp_constit_alone(make_full_app):
    async def list_tools(client):
        return {t.name for t in (await client.list_tools()).tools}
    tools = session(lambda: make_full_app(legi=False), list_tools)
    assert "get_decision" in tools and "get_article_at" not in tools


# Web

def page(client, url, status=200, source=WEB_SOURCE, **params):
    r = client.get(url, params=params)
    assert r.status_code == status, r.text
    assert r.headers["content-type"].startswith("text/html")
    assert source in r.text
    assert not REMOTE.search(r.text), REMOTE.search(r.text)
    return r.text


def test_web_decision_page(client):
    html = page(client, f"/constit/decisions/{DC_71_44}")
    assert "Décision n° 71-44 DC du 16/07/1971" in html
    assert DC_71_44 in html and "Non conformité partielle" in html
    assert "vigueur" not in html.lower()  # a decision has no validity
    page(client, "/constit/decisions/CONSTEXT000000000000", 404)


def test_web_decisions_list_and_number(client):
    html = page(client, "/constit/decisions")
    assert DELTA_QPC in html
    html = page(client, "/constit/decisions", numero="61-1")
    assert AUTR_61_1 in html and AR16_61_1 in html
    r = client.get("/constit/decisions", params={"numero": "2010-1 QPC"}, follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (302, f"/constit/decisions/{QPC_2010_1}")
    assert client.get("/constit", follow_redirects=False).headers["location"] == "/constit/decisions"
    assert client.get("/legi/decisions").status_code == 404


def test_web_search_decisions(client):
    html = page(client, "/recherche", q="liberté d'association", type="constit")
    assert f"/constit/decisions/{DC_71_44}" in html and "<mark>" in html


def test_web_home(client):
    html = client.get("/").text
    assert '<a href="/constit/decisions">Conseil constitutionnel (CONSTIT)</a>' in html
    assert "Corpus du 23/11/2026 · 21 décisions" in html
    assert WEB_SOURCE in html and LEGI_WEB_SOURCE in html
    assert '<ul class="latest">' not in html


def test_web_constit_alone(make_full_app):
    with TestClient(make_full_app(legi=False)) as c:
        html = page(c, "/")
        assert 'id="pinned"' not in html and "/legi/codes" not in html and 'type="date"' not in html
        html = page(c, "/recherche", q="association")  # « Tout »: the only fonds searchable
        assert DC_71_44 in html and "LEGI · articles" not in html


def test_api_mcp_filter_values(client, make_full_app):
    values = get(client, "/api/constit/filters")
    assert values["courts"] == values["formations"] == [] and {"DC", "QPC"} <= set(values["natures"])
    assert call(make_full_app, "list_decision_filters", fonds="constit") == values
