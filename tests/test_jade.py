"""JADE through the core, the REST API, the MCP server and the web pages (step 5.4, étape 6)."""

import pytest
from fastapi.testclient import TestClient
from test_constit import REMOTE
from test_mcp import session

from legiclone.store import Library
from legiclone.store.jade import JadeStore, normalize_application_number

SOURCE = "DILA, fonds JADE (open data Légifrance), corpus du 2026-11-28"
WEB_SOURCE = "DILA, fonds JADE (open data Légifrance), corpus du 28/11/2026"  # dates JJ/MM/AAAA on web pages
CE_2012 = "CETATEXT000025402136"  # ECLI, publiée (A), rapporteur public, plein contentieux
CE_1972 = "CETATEXT000007640101"  # requêtes 82263 et 82278, CONTENU vide
CE_1965 = "CETATEXT000007606290"  # NUMERO « 63099 ! 58711 »
CE_UNDATED = "CETATEXT000008050846"  # DATE_DEC 2999-01-01 → date inconnue
CAA_VERSAILLES = "CETATEXT000007422412"  # entité cp1252, <br> échappé
CAA_PARIS_1 = "CETATEXT000007441907"  # requête 01PA03752 partagée…
CAA_PARIS_2 = "CETATEXT000007443312"  # … avec celle-ci, même jour
TC_1999 = "CETATEXT000007604244"
TC_1873 = "CETATEXT000007605886"
TA_LYON = "CETATEXT000008210002"  # sans numéro
TA_NANTES = "CETATEXT000008206564"  # requête « 91-1310 »
INEDITE = "CETATEXT000055159997"  # delta, juge des référés, inédite
PERMIS = "CETATEXT000027434813"  # première réponse à « permis de construire »


# Core

@pytest.fixture(scope="module")
def store(jade_import):
    with JadeStore(jade_import[0], jade_import[1]) as s:
        yield s


def test_library_opens_jade(jade_import, constit_import):
    with Library.from_paths({"constit": (constit_import[0], None), "jade": (jade_import[0], None)}) as lib:
        assert [c.key for c in lib.corpora()] == ["constit", "jade"]
        assert lib.get("JADE").kind == "decisions"


def test_document(store):
    doc = store.document(CE_2012)
    assert (doc.fonds, doc.id, doc.kind, doc.nature, doc.date, doc.corpus_date) == (
        "JADE", CE_2012, "decision", None, "2012-02-22", "2026-11-28")
    assert store.document(CE_UNDATED).date is None
    assert store.document("CETATEXT000000000000") is None


def test_decision(store):
    d = store.decision(CE_2012)
    assert (d.court, d.degree, d.nature, d.date, d.number, d.case_numbers) == (
        "Conseil d'État", "CE", None, "2012-02-22", "333713", ("333713",))
    assert d.ecli == "ECLI:FR:CESSR:2012:333713.20120222"
    assert (d.published, d.recueil, d.appeal_type, d.public_rapporteur) == (
        True, "A", "Plein contentieux", "Mme Gaëlle Dumortier")
    assert d.title.startswith("Conseil d'État, 4ème et 5ème sous-sections réunies, 22/02/2012")
    assert d.text and d.summary and d.related == ()
    assert store.decision(CE_1972).case_numbers == ("82263", "82278") and store.decision(CE_1972).text == ""
    assert store.decision(CE_UNDATED).date is None
    tc = store.decision(TC_1999)
    assert (tc.court, tc.degree) == ("Tribunal des conflits", "TC")
    assert store.decision(TA_LYON).cited_texts and store.decision(TA_LYON).case_numbers == ()
    assert store.decision(INEDITE).published is False
    assert not any("\u0080" <= ch <= "\u009f" for ch in store.decision(CAA_VERSAILLES).text)
    assert store.decision("CETATEXT000000000000") is None


@pytest.mark.parametrize(("number", "nature", "expected"), [
    ("333713", None, [CE_2012]),
    ("82278", None, [CE_1972]),
    ("63099", None, [CE_1965]),
    ("63099 ! 58711", None, [CE_1965]),  # raw NUMERO
    ("01pa 03752", None, [CAA_PARIS_1, CAA_PARIS_2]),  # same day: by id
    ("01PA03752", "CE", []),
    ("91-1310", "ta", [TA_NANTES]),
    ("ecli:fr:cessr:2012:333713.20120222", None, [CE_2012]),
    ("999999", None, []),
])
def test_decisions_by_number(store, number, nature, expected):
    assert [h.id for h in store.decisions_by_number(number, nature)] == expected


def test_decisions_by_number_empty(store):
    with pytest.raises(ValueError):
        store.decisions_by_number("  ")


def test_normalize_application_number():
    assert normalize_application_number(" 26nt 02677 ") == "26NT02677"


def test_recent_and_degrees(store):
    assert store.natures() == [("CAA", 52), ("CE", 30), ("TA", 3), ("TC", 2)]
    assert [h.id for h in store.recent("TC")] == [TC_1999, TC_1873]
    hits = store.recent(limit=200)
    assert len(hits) == 87 and hits[-1].id == CE_UNDATED and hits[-1].date is None
    assert hits[0].date == "2026-11-27" and hits[0].nature == "CE"


def test_search(store):
    hits = store.search("permis de construire", "CAA", limit=5)
    assert hits[0].id == PERMIS and all(h.nature == "CAA" for h in hits) and "**" in hits[0].excerpt
    assert store.search("permis de construire", "TC") == []


def test_search_filters_and_sort(store):
    everything = store.search("permis de construire", limit=100)
    facets = store.facets()
    assert "Conseil d'État" in facets["court"] and "Juge unique" in facets["formation"]
    by_court = {c: store.search_count("permis de construire", court=c) for c in facets["court"]}
    assert sum(by_court.values()) == len(everything) and by_court["Cour administrative d'appel de Bordeaux"] == 2
    assert {h.nature for h in store.search("permis de construire", court="Cour administrative d'appel de Bordeaux",
                                           limit=100)} == {"CAA"}
    assert store.search_count("permis de construire", formation="Juge unique") < len(everything)
    asc = store.search("permis de construire", sort="date_asc", limit=100)
    dates = [h.date for h in asc if h.date]
    assert dates == sorted(dates) and len(asc) == len(everything)
    assert [h.id for h in asc if h.date is None] == [h.id for h in asc[len(dates):]]  # unknown dates last
    assert [h.date for h in store.search("permis de construire", sort="date_desc", limit=100) if h.date] == dates[::-1]
    year = dates[-1][:4]  # the most recent year with a hit
    period = store.search("permis de construire", date_from=f"{year}-01-01", date_to=f"{year}-12-31", limit=100)
    assert period and all(h.date.startswith(year) for h in period) and len(period) < len(everything)
    assert store.search_count("permis de construire", date_from=f"{year}-01-01", date_to=f"{year}-12-31") == len(period)


def test_search_count_document_count(store):
    assert store.search_count("permis de construire", "caa") == len(
        store.search("permis de construire", "CAA", limit=100)) == 8  # degree, case ignored
    assert store.search_count("permis de construire", "TC") == 0
    assert store.search_count("permis de construire", cap=2) == 3
    with pytest.raises(ValueError):
        store.search_count("")
    assert store.document_count() == 87 and store.document_label == "décisions"


def test_search_unavailable(jade_import):
    from legiclone.store.legi import SearchUnavailable

    with JadeStore(jade_import[0]) as s:
        assert not s.search_available
        with pytest.raises(SearchUnavailable):
            s.search("permis")


# REST API

@pytest.fixture(scope="module")
def client(make_full_app):
    with TestClient(make_full_app(jade=True)) as c:
        yield c


def get(client, url, status=200, **params):
    r = client.get(url, params=params)
    assert r.status_code == status, r.text
    body = r.json()
    assert (body["fonds"], body["source"], body["corpus_date"]) == ("JADE", SOURCE, "2026-11-28")
    return body["data"] if status == 200 else body["error"]


def test_api_corpora(client):
    data = client.get("/api/corpus").json()["data"]
    assert [(c["fonds"], c["corpus_date"]) for c in data][-1] == ("JADE", "2026-11-28")
    assert get(client, "/api/jade/corpus")["search_available"]


def test_api_decision(client):
    d = get(client, f"/api/jade/decisions/{CE_2012}")
    assert (d["id"], d["degree"], d["case_numbers"], d["date"], d["recueil"]) == (
        CE_2012, "CE", ["333713"], "2012-02-22", "A")
    assert "state" not in d and "valid_from" not in d
    assert get(client, f"/api/jade/decisions/{CE_UNDATED}")["date"] is None
    assert get(client, "/api/jade/decisions/CETATEXT000000000000", 404) == "Décision introuvable."


def test_api_document_and_lists(client):
    assert get(client, f"/api/jade/documents/{TC_1999}")["date"] == "1999-06-07"
    assert [h["id"] for h in get(client, "/api/jade/decisions", numero="01PA03752")] == [CAA_PARIS_1, CAA_PARIS_2]
    assert [h["id"] for h in get(client, "/api/jade/decisions", nature="TC")] == [TC_1999, TC_1873]
    assert get(client, "/api/jade/search", q="permis de construire", nature="CAA")[0]["id"] == PERMIS


# MCP

def call(make_full_app, tool, error=False, **args):
    r = session(lambda: make_full_app(jade=True), lambda c: c.call_tool(tool, args))
    assert r.is_error == error, r.content
    if error:
        return r.content[0].text
    body = r.structured_content
    assert (body["fonds"], body["source"], body["corpus_date"]) == ("JADE", SOURCE, "2026-11-28")
    return body["data"]


def test_mcp_instructions(make_full_app):
    async def instructions(client):
        return client.instructions
    text = session(lambda: make_full_app(jade=True), instructions)
    assert "CONSTIT, JADE" in text and "requête" in text


def test_mcp_decision_tools(make_full_app):
    d = call(make_full_app, "get_decision", fonds="jade", decision_id=CE_1965)
    assert (d["degree"], d["case_numbers"], d["date"]) == ("CE", ["58711", "63099"], "1965-03-08")
    assert SOURCE in call(make_full_app, "get_decision", error=True, fonds="jade", decision_id="X")
    hits = call(make_full_app, "find_decisions", fonds="JADE", number="82263")
    assert [h["id"] for h in hits] == [CE_1972]
    hits = call(make_full_app, "search_decisions", fonds="jade", query="permis de construire", nature="CAA")
    assert hits[0]["id"] == PERMIS


# Web

def page(client, url, status=200, **params):
    r = client.get(url, params=params)
    assert r.status_code == status, r.text
    assert r.headers["content-type"].startswith("text/html")
    assert WEB_SOURCE in r.text
    assert not REMOTE.search(r.text), REMOTE.search(r.text)
    return r.text


def test_web_decision_page(client):
    html = page(client, f"/jade/decisions/{CE_2012}")
    assert "<h1>Conseil d&#39;État, 4ème et 5ème sous-sections réunies, 22/02/2012, 333713" in html
    assert "<dt>Requête</dt><dd>333713</dd>" in html and "<dd>Publiée (catégorie A)</dd>" in html
    assert "<dt>Rapporteur public</dt><dd>Mme Gaëlle Dumortier</dd>" in html
    assert "<dt>Type de recours</dt><dd>Plein contentieux</dd>" in html and "<h2>Sommaire</h2>" in html
    assert "<dt>Nature</dt>" not in html and "<dt>Formation</dt>" in html  # no state nor validity (ADR 0005)
    assert "<dt>Requêtes</dt><dd>82263, 82278</dd>" in page(client, f"/jade/decisions/{CE_1972}")
    assert "<dd>date inconnue</dd>" in page(client, f"/jade/decisions/{CE_UNDATED}")
    assert "<dd>Inédite (catégorie C)</dd>" in page(client, f"/jade/decisions/{INEDITE}")
    page(client, "/jade/decisions/CETATEXT000000000000", 404)


def test_web_decisions_list_and_number(client):
    html = page(client, "/jade/decisions", nature="TC")
    assert TC_1999 in html and "requête 03107" in html and "Degré <select" in html
    assert 'placeholder="requête 519471, 26NT02677, ECLI…"' in html
    html = page(client, "/jade/decisions", numero="01PA03752")
    assert CAA_PARIS_1 in html and CAA_PARIS_2 in html
    r = client.get("/jade/decisions", params={"numero": "333713"}, follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (302, f"/jade/decisions/{CE_2012}")
    assert client.get("/jade", follow_redirects=False).headers["location"] == "/jade/decisions"


def test_web_search_and_home(client):
    html = page(client, "/recherche", q="permis de construire", type="jade")
    assert f"/jade/decisions/{PERMIS}" in html and "<mark>" in html
    html = client.get("/").text
    assert "Conseil d&#39;État et juridictions administratives (JADE)</a>" in html and WEB_SOURCE in html
    assert "Corpus du 28/11/2026" in html and 'href="/jade/decisions"' in html


def test_web_cass_unchanged(make_full_app):
    with TestClient(make_full_app(cass=True)) as c:
        html = c.get("/cass/decisions").text
    assert "pourvoi 24-85763, 26-81683" in html and "Nature <select" in html
