import pytest
from fastapi.testclient import TestClient

CODE_CIVIL = "LEGITEXT000006070721"
LOI_70_1208 = "JORFTEXT000000874448"
LOI_70_1208_V = "LEGITEXT000006068346"
ART_1240 = "LEGIARTI000032041571"
CHAPITRE_1ER = "LEGISCTA000032021488"
SOURCE = "DILA, fonds LEGI (open data Légifrance), corpus du 2026-11-16"


@pytest.fixture(scope="module")
def client(make_app):
    with TestClient(make_app()) as c:
        yield c


def get(client, url, status=200, **params):
    r = client.get(url, params=params)
    assert r.status_code == status, r.text
    body = r.json()
    # Every response, errors included, quotes the fonds, its source and its corpus date.
    assert (body["fonds"], body["source"], body["corpus_date"]) == ("LEGI", SOURCE, "2026-11-16")
    return body["data"] if status == 200 else body["error"]


def test_corpus(client):
    data = get(client, "/api/legi/corpus")
    assert (data["fonds"], data["last_update"], data["search_available"]) == ("LEGI", "20261116-104909", True)


def test_corpora(client):
    # Outside a fonds, each fonds loaded is quoted with its own source and corpus date.
    assert client.get("/api/corpus").json() == {"data": [{
        "fonds": "LEGI", "last_update": "20261116-104909", "corpus_date": "2026-11-16", "source": SOURCE,
        "search_available": True}]}
    r = client.get("/api/nope")
    assert r.status_code == 404
    assert r.json()["corpora"] == [{"fonds": "LEGI", "source": SOURCE, "corpus_date": "2026-11-16"}]


def test_documents(client):
    doc = get(client, f"/api/legi/documents/{ART_1240}")
    assert doc == {"fonds": "LEGI", "id": ART_1240, "kind": "article", "title": "Code civil, article 1240",
                   "nature": "ARTICLE", "date": "2016-10-01", "corpus_date": "2026-11-16"}
    text = get(client, f"/api/legi/documents/{LOI_70_1208_V}")
    assert (text["kind"], text["nature"], text["fonds"]) == ("texte", "LOI", "LEGI")
    assert "introuvable" in get(client, "/api/legi/documents/LEGIARTI000000000000", 404)
    get(client, f"/api/legi/documents/{LOI_70_1208}", 404)  # a cid is not a document
    r = client.get(f"/api/jorf/documents/{LOI_70_1208}")
    assert r.status_code == 404 and r.json()["error"] == "Fonds JORF non chargé."
    assert "corpora" in r.json()


def test_article_at_date(client):
    art = get(client, f"/api/legi/texts/{CODE_CIVIL}/articles/1240", date="2020-01-01")
    assert art["id"] == ART_1240
    assert (art["state"], art["valid_from"], art["valid_until"]) == ("VIGUEUR", "2016-10-01", None)
    assert art["text"].startswith("Tout fait quelconque de l'homme")
    assert art["text_title"] == "Code civil"


def test_article_by_id(client):
    assert get(client, f"/api/legi/articles/{ART_1240}")["num"] == "1240"
    assert "introuvable" in get(client, "/api/legi/articles/LEGIARTI000000000000", 404)


def test_article_not_in_force(client):
    get(client, f"/api/legi/texts/{CODE_CIVIL}/articles/1240", 404, date="1700-01-01")


@pytest.mark.parametrize("bad", ["2020-02-30", "01/01/2020", "2020-1-1"])
def test_invalid_date(client, bad):
    get(client, f"/api/legi/texts/{CODE_CIVIL}/articles/1240", 422, date=bad)


def test_history(client):
    versions = get(client, f"/api/legi/texts/{CODE_CIVIL}/articles/1242/history")
    assert [v["id"] for v in versions] == ["LEGIARTI000006437058", "LEGIARTI000032041559", "LEGIARTI000051786000"]
    get(client, f"/api/legi/texts/{CODE_CIVIL}/articles/99999/history", 404)


def test_texts(client):
    v = get(client, f"/api/legi/texts/{LOI_70_1208}", date="2010-01-01")
    assert (v["id"], v["state"], v["valid_until"]) == ("LEGITEXT000006068346", "ABROGE", "2022-02-16")
    assert get(client, "/api/legi/text-versions/LEGITEXT000006068346")["cid"] == LOI_70_1208
    get(client, f"/api/legi/texts/{LOI_70_1208}", 404, date="2023-01-01")


def test_toc(client):
    toc = get(client, f"/api/legi/texts/{CODE_CIVIL}/toc", parent=CHAPITRE_1ER, date="2020-01-01")
    assert [e["num"] for e in toc] == ["1240", "1241", "1242", "1243", "1244"]
    assert all(e["kind"] == "article" for e in toc)
    assert any(e["kind"] == "section" for e in get(client, f"/api/legi/texts/{CODE_CIVIL}/toc", date="2020-01-01"))


def test_links(client):
    links = get(client, f"/api/legi/links/{ART_1240}")
    assert {"direction": "source", "link_type": "CONCORDANCE", "other_id": "LEGIARTI000006438819",
            "other_cid": CODE_CIVIL, "other_title": "Code civil - art. 1382 (M)"} in links


def test_search_articles(client):
    hits = get(client, "/api/legi/search/articles", q="dommage autrui", date="2020-01-01")
    hit = next(h for h in hits if h["id"] == ART_1240)
    assert (hit["num"], hit["text_title"], hit["state"]) == ("1240", "Code civil", "VIGUEUR")
    assert ART_1240 not in [h["id"] for h in get(client, "/api/legi/search/articles", q="dommage autrui",
                                                  date="2010-01-01")]
    all_hits = get(client, "/api/legi/search/articles", q="responsabilite", limit=100)
    assert get(client, "/api/legi/search/articles", q="responsabilite", limit=1, offset=1) == all_hits[1:2]


def test_search_texts(client):
    assert get(client, "/api/legi/search/texts", q="civil")[0]["cid"] == CODE_CIVIL
    assert get(client, "/api/legi/search/texts", q="civil", nature="LOI") == []


def test_search_filters(client):
    url = "/api/legi/search/articles"
    assert {h["state"] for h in get(client, url, q="loi", limit=100)} == {"VIGUEUR"}  # default: in force
    assert {h["state"] for h in get(client, url, q="loi", validity="all", limit=100)} == {"ABROGE", "MODIFIE", "VIGUEUR"}
    assert {h["state"] for h in get(client, url, q="loi", state="ABROGE", limit=100)} == {"ABROGE"}  # `state`: as before
    assert {h["state"] for h in get(client, url, q="loi", date="2000-01-01")} == {"MODIFIE"}  # `date`: as before
    repealed = get(client, url, q="loi", validity="repealed")
    assert [h["id"] for h in repealed] == ["LEGIARTI000006272797", "LEGIARTI000006645952"]
    assert {h["state"] for h in repealed} == {"ABROGE"} and all(h["valid_until"] for h in repealed)
    assert get(client, url, q="responsabilite", validity="all", nature="LOI") == []
    got = get(client, url, q="responsabilite", validity="all", date_from="1990-01-01", date_to="2016-10-01",
              sort="date_desc")
    assert [h["valid_from"] for h in got] == ["2016-10-01", "2009-03-01", "1995-08-05"]
    texts = "/api/legi/search/texts"
    assert [h["state"] for h in get(client, texts, q="loi")] == ["VIGUEUR"]
    assert [h["id"] for h in get(client, texts, q="loi", validity="repealed")] == [
        "LEGITEXT000006068346", "LEGITEXT000005621204"]
    assert [h["id"] for h in get(client, texts, q="loi", validity="all", date_from="1990-01-01",
                                 date_to="2000-01-01")] == ["LEGITEXT000005621204"]
    assert get(client, texts, q="loi", validity="all", sort="date_desc", limit=1)[0]["id"] == "LEGITEXT000047817427"


@pytest.mark.parametrize("params", [{"validity": "vigueur"}, {"sort": "nature"}, {"date_from": "hier"},
                                    {"date_to": "2026-02-31"}, {"date_from": "2026-1-1"}])
def test_search_bad_filters(client, params):
    for url in ("/api/legi/search/articles", "/api/legi/search/texts"):
        assert get(client, url, 422, q="loi", **params)  # message of the error: 422 handlers


@pytest.mark.parametrize("params", [{"q": ""}, {"q": '  "" '}, {"q": "civil", "limit": 0},
                                    {"q": "civil", "limit": 101}, {"q": "civil", "offset": -1}, {}])
def test_search_bad_params(client, params):
    get(client, "/api/legi/search/texts", 422, **params)


def test_search_unavailable(make_app):
    with TestClient(make_app(fts=False)) as c:
        assert get(c, "/api/legi/corpus")["search_available"] is False
        assert "absent" in get(c, "/api/legi/search/articles", 503, q="dommage")
        get(c, f"/api/legi/articles/{ART_1240}")  # reading still works


def test_unknown_route(client):
    get(client, "/api/legi/nope", 404)


def test_openapi_local_and_no_remote_docs(client):
    assert "/api/legi/search/articles" in client.get("/api/openapi.json").json()["paths"]
    # Swagger UI and ReDoc would load their assets from a CDN (ADR 0003).
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404


def test_codes(client):
    codes = get(client, "/api/legi/codes")
    assert [(c["cid"], c["title"], c["state"]) for c in codes] == [
        (CODE_CIVIL, "Code civil", "VIGUEUR"),
        ("LEGITEXT000006072050", "Code du travail", "VIGUEUR"),
        ("LEGITEXT000006071029", "Code pénal", "ABROGE"),
        ("LEGITEXT000006070719", "Code pénal", "VIGUEUR"),
    ]


def test_section(client):
    s = get(client, f"/api/legi/sections/{CHAPITRE_1ER}", date="2020-01-01")
    assert (s["cid"], s["num"], s["valid_from"]) == (CODE_CIVIL, "Chapitre Ier", "2016-10-01")
    assert [a["num"] for a in s["ancestors"]] == ["Livre III", "Titre III", "Sous-titre II"]
    assert set(s["ancestors"][0]) == {"id", "num", "title"}
    assert "introuvable" in get(client, f"/api/legi/sections/{CHAPITRE_1ER}", 404, date="2010-01-01")
    get(client, f"/api/legi/sections/{CHAPITRE_1ER}", 422, date="2020-13-01")
