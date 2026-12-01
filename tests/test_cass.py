"""CASS through the core, the REST API, the MCP server and the web pages (step 5.3, étape 6)."""

import pytest
from fastapi.testclient import TestClient
from test_constit import REMOTE
from test_mcp import session

from legiclone.models import RelatedDecision
from legiclone.store import Library
from legiclone.store.cass import CassStore, normalize_case_number

SOURCE = "DILA, fonds CASS (open data Légifrance), corpus du 2026-11-25"
WEB_SOURCE = "DILA, fonds CASS (open data Légifrance), corpus du 25/11/2026"  # dates JJ/MM/AAAA on web pages
TC_1993 = "JURITEXT000007029338"  # Tribunal des conflits: no formation, no nature
AVIS_2008 = "JURITEXT000019025171"  # nature AVIS, pourvoi 08-00.001
MIXTE_2009 = "JURITEXT000021472282"  # pourvoi 08-13.643, SUITE_PROCEDURALE to a court of appeal
CA_POITIERS = "JURITEXT000018641658"  # not in CASS
AP_2020 = "JURITEXT000042128145"  # pourvois 18-18.542 and 18-21.814, judged again in 2022
AP_2022 = "JURITEXT000045733406"
SOC_59 = "JURITEXT000055136502"  # 59 pourvois
NO_TEXT = "JURITEXT000035625020"  # CONTENU empty


# Core

@pytest.fixture(scope="module")
def store(cass_import):
    with CassStore(cass_import[0], cass_import[1]) as s:
        yield s


def test_library_opens_cass(cass_import, constit_import):
    with Library.from_paths({"constit": (constit_import[0], None), "cass": (cass_import[0], None)}) as lib:
        assert [c.key for c in lib.corpora()] == ["constit", "cass"]
        assert lib.get("CASS").kind == "decisions"


def test_document(store):
    doc = store.document(AVIS_2008)
    assert (doc.fonds, doc.id, doc.kind, doc.nature, doc.date, doc.corpus_date) == (
        "CASS", AVIS_2008, "decision", "AVIS", "2008-04-07", "2026-11-25")
    assert store.document("JURITEXT000000000000") is None


def test_decision(store):
    d = store.decision(MIXTE_2009)
    assert (d.court, d.formation, d.nature, d.date, d.solution) == (
        "Cour de cassation", "CHAMBRE_MIXTE", "ARRET", "2009-12-11", "Rejet")
    assert d.case_numbers == ("08-13643",) and d.bulletin == "Bulletin 2009, Chambre mixte, n° 3"
    assert d.appealed_court == "Cour d'appel de Poitiers"
    assert d.summary.startswith("JUGEMENTS ET ARRETS - Nullité") and "\n\n" in d.summary  # SCT entries, in order
    assert d.cited_texts[0] == "Sur le numéro 1 : articles 454 et 459 du code de procédure civile"
    assert d.related == (RelatedDecision("source", CA_POITIERS, "2007-06-26",
                                         "Cour d'appel de Poitiers, 26 juin 2007, 06/3241", False),)
    assert "<br" not in d.text and d.text
    assert (d.nor, d.law_number, d.referrals) == (None, None, "")  # CONSTIT fields stay empty
    assert not hasattr(d, "state") and not hasattr(d, "valid_from")


def test_decision_tribunal_des_conflits(store):
    d = store.decision(TC_1993)
    assert (d.court, d.formation, d.nature, d.ecli) == ("Tribunal des conflits", None, None, None)
    assert d.case_numbers == ("27-34000",)
    assert store.decision(SOC_59).case_numbers[:2] == ("25-17982", "25-17983")
    assert len(store.decision(SOC_59).case_numbers) == 59
    assert store.decision(NO_TEXT).text == ""


@pytest.mark.parametrize("number, expected", [
    ("07-21.881", "07-21881"), ("07-21881", "07-21881"), (" 6c-rd.036 ", "6C-RD036"), ("08 - 13.643", "08-13643"),
])
def test_normalize_case_number(number, expected):
    assert normalize_case_number(number) == expected


@pytest.mark.parametrize("number, nature, expected", [
    ("08-13.643", None, [MIXTE_2009]),
    ("08-13643", None, [MIXTE_2009]),
    ("18-18.542", None, [AP_2022, AP_2020]),  # same pourvoi judged twice, most recent first
    ("18-21814", "ARRET", [AP_2022, AP_2020]),
    ("08-13.643", "AVIS", []),
    ("ECLI:FR:CCASS:2020:AP00653", None, [AP_2020]),
    ("ecli:fr:ccass:2020:ap00653", None, [AP_2020]),
    ("P2000653", None, [AP_2020]),  # register number
    ("08-13", None, []),  # never a partial number
])
def test_decisions_by_number(store, number, nature, expected):
    assert [h.id for h in store.decisions_by_number(number, nature)] == expected


def test_hit_number_is_pourvois(store):
    hit = store.decisions_by_number("P2000653")[0]
    assert (hit.number, hit.nature, hit.date) == ("18-18542, 18-21814", "ARRET", "2020-07-10")
    with pytest.raises(ValueError):
        store.decisions_by_number("  ")


def test_recent_and_natures(store):
    hits = store.recent(limit=3)
    assert [h.date for h in hits] == ["2026-11-24"] * 3
    assert [h.id for h in store.recent("AVIS")] == [AVIS_2008]
    assert dict(store.natures()) == {"ARRET": 39, "AUTRES_DECISIONS": 2, "AVIS": 1, "ORDONNANCE": 1}


def test_search(store):
    hits = store.search("engagement maritime")
    assert hits[0].id == "JURITEXT000019425557" and "**" in hits[0].excerpt
    assert AVIS_2008 in [h.id for h in store.search("saisine pour avis")]  # found in the sommaire
    assert [h.id for h in store.search("saisine pour avis", nature="AVIS")] == [AVIS_2008]
    assert "JURITEXT000055143237" in [h.id for h in store.search("detention")]  # accents ignored


def test_search_count_document_count(store):
    assert store.search_count("saisine pour avis", "AVIS") == 1
    n = store.search_count("cassation")
    assert n == len(store.search("cassation", limit=100)) and n > 3
    assert store.search_count("cassation", cap=3) == 4
    with pytest.raises(ValueError):
        store.search_count("  ")
    assert store.document_count() == 44 and store.document_label == "décisions"


def test_search_filters_and_sort(store):
    everything = store.search("cassation", limit=100)
    dated = [h.date for h in store.search("cassation", sort="date_asc", limit=100)]
    assert dated == sorted(dated) and len(dated) == len(everything)
    assert [h.date for h in store.search("cassation", sort="date_desc", limit=100)] == dated[::-1]
    period = store.search("cassation", date_from="2008-01-01", date_to="2009-12-31", limit=100)
    assert period and all("2008-01-01" <= h.date <= "2009-12-31" for h in period)
    assert store.search_count("cassation", date_from="2008-01-01", date_to="2009-12-31") == len(period)
    facets = store.facets()
    assert facets["court"] == ["Cour de cassation", "Tribunal des conflits"] and "CHAMBRE_MIXTE" in facets["formation"]
    by_court = {c: store.search_count("cassation", court=c) for c in facets["court"]}
    assert all(by_court.values()) and sum(by_court.values()) == len(everything)
    mixte = store.search("cassation", formation="CHAMBRE_MIXTE", limit=100)
    assert 0 < len(mixte) < len(everything) and MIXTE_2009 in [h.id for h in mixte]
    assert store.search_count("cassation", formation="CHAMBRE_MIXTE", court="Tribunal des conflits") == 0
    for bad in ({"sort": "x"}, {"date_from": "2008-1-1"}, {"date_to": "demain"}):
        with pytest.raises(ValueError):
            store.search("cassation", **bad)


def test_search_unavailable(cass_import):
    from legiclone.store.legi import SearchUnavailable

    with CassStore(cass_import[0]) as s:
        assert not s.search_available
        with pytest.raises(SearchUnavailable):
            s.search("cassation")
        with pytest.raises(SearchUnavailable):
            s.search_count("cassation")


# REST API

@pytest.fixture(scope="module")
def client(make_full_app):
    with TestClient(make_full_app(cass=True)) as c:
        yield c


def get(client, url, status=200, **params):
    r = client.get(url, params=params)
    assert r.status_code == status, r.text
    body = r.json()
    assert (body["fonds"], body["source"], body["corpus_date"]) == ("CASS", SOURCE, "2026-11-25")
    return body["data"] if status == 200 else body["error"]


def test_api_corpora(client):
    data = client.get("/api/corpus").json()["data"]
    assert [(c["fonds"], c["corpus_date"]) for c in data][-1] == ("CASS", "2026-11-25")
    assert get(client, "/api/cass/corpus")["search_available"]


def test_api_decision(client):
    d = get(client, f"/api/cass/decisions/{MIXTE_2009}")
    assert (d["id"], d["formation"], d["case_numbers"], d["date"]) == (MIXTE_2009, "CHAMBRE_MIXTE", ["08-13643"],
                                                                       "2009-12-11")
    assert d["related"][0]["id"] == CA_POITIERS and d["related"][0]["in_fonds"] is False
    assert "state" not in d and "valid_from" not in d
    assert get(client, f"/api/cass/decisions/{TC_1993}")["nature"] is None
    assert get(client, "/api/cass/decisions/JURITEXT000000000000", 404) == "Décision introuvable."


def test_api_document_and_lists(client):
    assert get(client, f"/api/cass/documents/{AVIS_2008}")["date"] == "2008-04-07"
    assert [h["id"] for h in get(client, "/api/cass/decisions", numero="18-18.542")] == [AP_2022, AP_2020]
    assert len(get(client, "/api/cass/decisions", nature="ARRET", limit=2)) == 2
    assert get(client, "/api/cass/search", q="engagement maritime")[0]["id"] == "JURITEXT000019425557"


# MCP

def call(make_full_app, tool, error=False, **args):
    r = session(lambda: make_full_app(cass=True), lambda c: c.call_tool(tool, args))
    assert r.is_error == error, r.content
    if error:
        return r.content[0].text
    body = r.structured_content
    assert (body["fonds"], body["source"], body["corpus_date"]) == ("CASS", SOURCE, "2026-11-25")
    return body["data"]


def test_api_mcp_search_filters(client, make_full_app):
    url = "/api/cass/search"
    asc = get(client, url, q="cassation", sort="date_asc", limit=100)
    assert [h["date"] for h in asc] == sorted(h["date"] for h in asc)
    desc = get(client, url, q="cassation", sort="date_desc", limit=100)
    assert [h["date"] for h in desc] == [h["date"] for h in asc][::-1]
    mixte = get(client, url, q="cassation", formation="CHAMBRE_MIXTE", court="Cour de cassation")
    assert MIXTE_2009 in [h["id"] for h in mixte] and 0 < len(mixte) < len(asc)
    assert all("2008-01-01" <= h["date"] <= "2009-12-31" for h in get(
        client, url, q="cassation", date_from="2008-01-01", date_to="2009-12-31"))
    assert get(client, url, 422, q="cassation", sort="x") and get(client, url, 422, q="cassation", date_from="hier")
    hits = call(make_full_app, "search_decisions", fonds="cass", query="cassation", formation="CHAMBRE_MIXTE",
                sort="date_desc", date_to="2009-12-31")
    assert hits and {h["id"] for h in hits} <= {h["id"] for h in mixte} and all(h["date"] <= "2009-12-31" for h in hits)
    assert "Paramètre invalide (sort" in call(make_full_app, "search_decisions", error=True, fonds="cass",
                                              query="cassation", sort="x")


def test_mcp_instructions(make_full_app):
    async def instructions(client):
        return client.instructions
    text = session(lambda: make_full_app(cass=True), instructions)
    assert "CONSTIT, CASS" in text and "pourvoi" in text


def test_mcp_decision_tools(make_full_app):
    d = call(make_full_app, "get_decision", fonds="cass", decision_id=AVIS_2008)
    assert (d["nature"], d["case_numbers"], d["date"]) == ("AVIS", ["08-00001"], "2008-04-07")
    assert SOURCE in call(make_full_app, "get_decision", error=True, fonds="cass", decision_id="X")
    hits = call(make_full_app, "find_decisions", fonds="CASS", number="18-21.814")
    assert [h["id"] for h in hits] == [AP_2022, AP_2020]
    hits = call(make_full_app, "search_decisions", fonds="cass", query="saisine pour avis", nature="AVIS")
    assert [h["id"] for h in hits] == [AVIS_2008]


# Web

def page(client, url, status=200, **params):
    r = client.get(url, params=params)
    assert r.status_code == status, r.text
    assert r.headers["content-type"].startswith("text/html")
    assert WEB_SOURCE in r.text
    assert not REMOTE.search(r.text), REMOTE.search(r.text)
    return r.text


def test_web_decision_page(client):
    html = page(client, f"/cass/decisions/{MIXTE_2009}")
    assert "<h1>Cour de cassation, Chambre mixte, 11 décembre 2009, 08-13.643, Publié au bulletin</h1>" in html
    assert "CHAMBRE_MIXTE" in html and "08-13643" in html and "Bulletin 2009, Chambre mixte" in html
    assert "<h2>Sommaire</h2>" in html and "Textes appliqués" in html
    assert "Cour d&#39;appel de Poitiers, 26 juin 2007" in html and f'/cass/decisions/{CA_POITIERS}"' not in html
    assert "vigueur" not in html.lower()
    html = page(client, f"/cass/decisions/{TC_1993}")
    assert "<dt>Formation</dt>" not in html and "<dt>Nature</dt>" not in html
    assert "Texte non publié" in page(client, f"/cass/decisions/{NO_TEXT}")
    page(client, "/cass/decisions/JURITEXT000000000000", 404)


def test_web_decisions_list_and_number(client):
    html = page(client, "/cass/decisions")
    assert "JURITEXT000055143288" in html and "pourvoi 24-85763, 26-81683" in html
    assert 'placeholder="pourvoi 07-21.881, ECLI…"' in html
    html = page(client, "/cass/decisions", numero="18-18.542")
    assert AP_2020 in html and AP_2022 in html
    r = client.get("/cass/decisions", params={"numero": "08-13.643"}, follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (302, f"/cass/decisions/{MIXTE_2009}")
    assert client.get("/cass", follow_redirects=False).headers["location"] == "/cass/decisions"


def test_web_search_filters(client):
    html = page(client, "/recherche", q="cassation", type="cass")
    assert 'name="juridiction"' in html and 'name="formation"' in html and 'name="vigueur"' not in html
    html = page(client, "/recherche", q="cassation", type="cass", formation="CHAMBRE_MIXTE", tri="ancien",
                du="2008-01-01", au="2009-12-31")
    assert MIXTE_2009 in html and "formation : " in html and "du 01/01/2008 au 31/12/2009" in html
    assert '<option value="CHAMBRE_MIXTE" selected>' in html
    assert "JURITEXT000055143288" not in page(client, "/recherche", q="cassation", type="cass", juridiction="Tribunal des conflits")
    assert "invalide" in page(client, "/recherche", q="cassation", type="cass", du="hier")


def test_web_search_and_home(client):
    html = page(client, "/recherche", q="engagement maritime", type="cass")
    assert "/cass/decisions/JURITEXT000019425557" in html and "<mark>" in html
    html = client.get("/").text
    assert '<a href="/cass/decisions">Cour de cassation (CASS)</a>' in html and WEB_SOURCE in html
    assert "Corpus du 25/11/2026 · 44 décisions" in html


def test_web_constit_unchanged(client):
    from test_constit import DC_71_44

    html = client.get(f"/constit/decisions/{DC_71_44}").text
    assert "<h1>Décision n° 71-44 DC du 16/07/1971</h1>" in html


def test_api_mcp_filter_values(client, make_full_app):
    values = get(client, "/api/cass/filters")
    assert values["courts"] == ["Cour de cassation", "Tribunal des conflits"] and "CHAMBRE_MIXTE" in values["formations"]
    assert "ARRET" in values["natures"]
    assert call(make_full_app, "list_decision_filters", fonds="cass") == values
