"""MCP server, called over HTTP through the full app, as a client would (ADR 0003)."""

import asyncio

import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

CODE_CIVIL = "LEGITEXT000006070721"
LOI_70_1208 = "JORFTEXT000000874448"
LOI_70_1208_V = "LEGITEXT000006068346"
ART_1240 = "LEGIARTI000032041571"
CHAPITRE_1ER = "LEGISCTA000032021488"
SOURCE = "DILA, fonds LEGI (open data Légifrance), corpus du 2026-11-16"
TOOLS = {"corpus_info", "get_document", "get_article_at", "get_article", "get_article_history", "list_codes", "get_text",
         "get_toc", "get_section", "get_links", "search_articles", "search_texts"}


def session(make_app, fn, host="127.0.0.1:8000"):
    """Run `await fn(client)` against the `/mcp` endpoint of a new app from `make_app()`.

    A new app each time: its lifespan (MCP session manager) can only run once.
    """
    app = make_app()
    async def main():
        async with app.router.lifespan_context(app):
            transport = httpx2.ASGITransport(app=app)
            async with (
                httpx2.AsyncClient(transport=transport, base_url=f"http://{host}") as http,
                Client(streamable_http_client(f"http://{host}/mcp", http_client=http)) as client,
            ):
                return await fn(client)
    return asyncio.run(main())


@pytest.fixture(scope="module")
def app(make_app):
    return make_app


@pytest.fixture(scope="module")
def call(app):
    """`call(tool, **args)`: the data of a successful result, or the message of an error."""
    def call(tool, error=False, **args):
        r = session(app, lambda c: c.call_tool(tool, args))
        assert r.is_error == error, r.content
        if error:
            # Errors quote the source and the corpus date too.
            assert SOURCE in r.content[0].text
            return r.content[0].text
        body = r.structured_content
        assert (body["fonds"], body["source"], body["corpus_date"]) == ("LEGI", SOURCE, "2026-11-16")
        return body["data"]
    return call


def test_tools_read_only(app):
    async def list_tools(client):
        return (await client.list_tools()).tools, client.instructions
    tools, instructions = session(app, list_tools)
    assert {t.name for t in tools} == TOOLS
    assert all(t.annotations.read_only_hint and not t.annotations.open_world_hint for t in tools)
    assert all(t.description and t.output_schema for t in tools)
    assert "LEGIARTI" in instructions


def test_corpus(app):
    # One entry per fonds loaded, each with its own source and corpus date.
    r = session(app, lambda c: c.call_tool("corpus_info", {}))
    assert r.structured_content == {"data": [{
        "fonds": "LEGI", "last_update": "20261116-104909", "corpus_date": "2026-11-16", "source": SOURCE,
        "search_available": True}]}


def test_get_document(call):
    doc = call("get_document", fonds="legi", document_id=ART_1240)
    assert doc == {"fonds": "LEGI", "id": ART_1240, "kind": "article", "title": "Code civil, article 1240",
                   "nature": "ARTICLE", "date": "2016-10-01", "corpus_date": "2026-11-16"}
    assert call("get_document", fonds="LEGI", document_id=LOI_70_1208_V)["kind"] == "texte"
    assert "introuvable" in call("get_document", error=True, fonds="legi", document_id="LEGIARTI000000000000")
    assert "Fonds JORF non chargé" in call("get_document", error=True, fonds="jorf", document_id="JORFTEXT1")


def test_article_at_date(call):
    art = call("get_article_at", cid=CODE_CIVIL, num="1240", date="2020-01-01")
    assert (art["id"], art["state"], art["valid_from"], art["valid_until"]) == (
        ART_1240, "VIGUEUR", "2016-10-01", None)
    assert art["text"].startswith("Tout fait quelconque de l'homme")
    assert art["text_title"] == "Code civil"
    assert call("get_article", article_id=ART_1240) == art


@pytest.mark.parametrize("bad", ["2020-02-30", "2020-1-1"])
def test_invalid_date(call, bad):
    call("get_article_at", error=True, cid=CODE_CIVIL, num="1240", date=bad)


def test_not_found(call):
    call("nope", error=True)
    assert "introuvable" in call("get_article", error=True, article_id="LEGIARTI000000000000")
    assert "introuvable" in call("get_article_history", error=True, cid=CODE_CIVIL, num="99999")
    assert "introuvable" in call("get_text", error=True, cid=LOI_70_1208, date="2023-01-01")


def test_history(call):
    versions = call("get_article_history", cid=CODE_CIVIL, num="1242")
    assert [v["id"] for v in versions] == ["LEGIARTI000006437058", "LEGIARTI000032041559", "LEGIARTI000051786000"]


def test_texts_and_toc(call):
    v = call("get_text", cid=LOI_70_1208, date="2010-01-01")
    assert (v["id"], v["state"], v["valid_until"]) == ("LEGITEXT000006068346", "ABROGE", "2022-02-16")
    assert [c["title"] for c in call("list_codes")][:2] == ["Code civil", "Code du travail"]
    toc = call("get_toc", cid=CODE_CIVIL, parent=CHAPITRE_1ER, date="2020-01-01")
    assert [e["num"] for e in toc] == ["1240", "1241", "1242", "1243", "1244"]
    s = call("get_section", section_id=CHAPITRE_1ER, date="2020-01-01")
    assert [a["num"] for a in s["ancestors"]] == ["Livre III", "Titre III", "Sous-titre II"]


def test_links(call):
    assert {"direction": "source", "link_type": "CONCORDANCE", "other_id": "LEGIARTI000006438819",
            "other_cid": CODE_CIVIL, "other_title": "Code civil - art. 1382 (M)"} in call("get_links", object_id=ART_1240)


def test_search(call):
    hits = call("search_articles", query="dommage autrui", date="2020-01-01")
    assert ART_1240 in [h["id"] for h in hits]
    assert call("search_texts", query="civil")[0]["cid"] == CODE_CIVIL
    assert call("search_texts", query="civil", nature="LOI") == []
    assert "Paramètre invalide (limit" in call("search_texts", error=True, query="civil", limit=101)
    assert "Recherche vide" in call("search_texts", error=True, query='  "" ')


def test_search_filters(call):
    assert {h["state"] for h in call("search_articles", query="loi", limit=100)} == {"VIGUEUR"}  # default: in force
    assert {h["state"] for h in call("search_articles", query="loi", validity="all", limit=100)} == {
        "ABROGE", "MODIFIE", "VIGUEUR"}
    assert {h["state"] for h in call("search_articles", query="loi", date="2000-01-01")} == {"MODIFIE"}
    repealed = call("search_articles", query="loi", validity="repealed")
    assert [h["id"] for h in repealed] == ["LEGIARTI000006272797", "LEGIARTI000006645952"]
    assert call("search_articles", query="responsabilite", validity="all", nature="LOI") == []
    got = call("search_articles", query="responsabilite", validity="all", date_from="1990-01-01",
               date_to="2016-10-01", sort="date_asc")
    assert [h["valid_from"] for h in got] == ["1995-08-05", "2009-03-01", "2016-10-01"]
    assert [h["state"] for h in call("search_texts", query="loi")] == ["VIGUEUR"]
    assert [h["id"] for h in call("search_texts", query="loi", validity="repealed")] == [
        "LEGITEXT000006068346", "LEGITEXT000005621204"]
    assert call("search_texts", query="loi", validity="all", sort="date_desc", limit=1)[0]["id"] == (
        "LEGITEXT000047817427")
    assert "Paramètre invalide (validity" in call("search_texts", error=True, query="loi", validity="vigueur")
    assert "Paramètre invalide (sort" in call("search_texts", error=True, query="loi", sort="nature")
    assert "Date de début invalide" in call("search_articles", error=True, query="loi", date_from="2026-02-31")


def test_search_unavailable(make_app):
    r = session(lambda: make_app(fts=False), lambda c: c.call_tool("search_articles", {"query": "dommage"}))
    assert r.is_error and "absent" in r.content[0].text


def test_dns_rebinding_rejected_on_loopback(app):
    # Served on 127.0.0.1, a request with a foreign Host is refused (a web page could not reach the server).
    with pytest.raises(Exception):  # noqa: B017 (le refus remonte du client MCP sous une forme non typée)
        session(app, lambda c: c.list_tools(), host="attaquant.example")


def test_other_host_allowed_when_not_loopback(make_app):
    # Served on another address (Docker), access control belongs to the network.
    app = lambda: make_app(host="0.0.0.0")
    assert len(session(app, lambda c: c.list_tools(), host="legiclone:8000").tools) == len(TOOLS)
