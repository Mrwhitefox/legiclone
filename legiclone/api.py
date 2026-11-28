"""REST API: a thin FastAPI adapter over the core (ADR 0003), with the MCP server (`legiclone.mcp`) at `/mcp`.

Every response, errors included, is an envelope carrying the DILA source and the corpus date.
The web pages (`legiclone.web`) are served by the same app; outside `/api`, errors are HTML pages.
No interactive documentation: Swagger UI and ReDoc would load their assets from a CDN. The OpenAPI
schema stays available at `/api/openapi.json`.
"""

from dataclasses import asdict
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from legiclone.mcp import create_mcp, mcp_routes
from legiclone.models import Article, ArticleHit, ArticleVersion, Link, Section, Text, TextHit, TocEntry
from legiclone.store.legi import MAX_LIMIT, LegiStore, SearchUnavailable
from legiclone.web import mount_web, render_error

PREFIX = "/api/legi"

DateParam = Annotated[
    str | None,
    Query(alias="date", description="Date de vigueur `AAAA-MM-JJ` (défaut : aujourd'hui).",
          pattern=r"^\d{4}-\d{2}-\d{2}$"),
]
SearchDateParam = Annotated[
    str | None,
    Query(alias="date", description="Ne garder que les versions en vigueur à cette date `AAAA-MM-JJ`.",
          pattern=r"^\d{4}-\d{2}-\d{2}$"),
]


class Envelope[T](BaseModel):
    source: str
    corpus_date: str
    data: T


class Error(BaseModel):
    source: str
    corpus_date: str
    error: str


class Corpus(BaseModel):
    fonds: str
    last_update: str
    corpus_date: str
    source: str
    search_available: bool


def create_app(db_path, fts_path=None, host="127.0.0.1"):
    """The API over the LEGI corpus at `db_path` (and its full-text index at `fts_path`).

    The MCP server is served at `/mcp`. `host` is the address served (see `mcp_routes`).
    """
    store = LegiStore(db_path, fts_path)
    corpus = store.corpus
    mcp = create_mcp(store)

    def envelope(data):
        return {"source": corpus.source, "corpus_date": corpus.corpus_date, "data": data}

    def error(status, message, request=None):
        if request is not None and not request.url.path.startswith("/api"):
            return render_error(request, status, message)
        return JSONResponse(
            {"source": corpus.source, "corpus_date": corpus.corpus_date, "error": message}, status_code=status
        )

    def found(obj, what):
        if obj is None:
            raise HTTPException(404, f"{what} introuvable.")
        return envelope(asdict(obj))

    async def lifespan(app):
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            store.close()

    app = FastAPI(
        title="LegiClone",
        description="Miroir hors ligne des fonds open data de la DILA (Légifrance). Lecture seule.",
        version="0.0.0",
        openapi_url="/api/openapi.json",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
        responses={404: {"model": Error}, 422: {"model": Error}},
    )
    app.state.store = store

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        detail = exc.detail if isinstance(exc.detail, str) else "Erreur."
        if exc.status_code == 404 and detail == "Not Found":
            detail = "Page introuvable."
        return error(exc.status_code, detail, request)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        details = "; ".join(f"{e['loc'][-1]} : {e['msg']}" for e in exc.errors())
        return error(422, f"Paramètre invalide ({details}).", request)

    @app.exception_handler(ValueError)
    async def value_error(request: Request, exc: ValueError):
        return error(422, str(exc), request)

    @app.exception_handler(SearchUnavailable)
    async def search_unavailable(request: Request, exc: SearchUnavailable):
        return error(503, f"Recherche indisponible : {exc}", request)

    # Corpus

    @app.get(f"{PREFIX}/corpus", response_model=Envelope[Corpus], summary="Corpus chargé")
    def get_corpus():
        return envelope({
            "fonds": corpus.fonds, "last_update": corpus.last_update, "corpus_date": corpus.corpus_date,
            "source": corpus.source, "search_available": store.search_available,
        })

    # Articles

    @app.get(f"{PREFIX}/articles/{{article_id}}", response_model=Envelope[Article],
             summary="Version d'article par identifiant (LEGIARTI…)")
    def get_article(article_id: str):
        return found(store.article(article_id), "Article")

    @app.get(f"{PREFIX}/texts/{{cid}}/articles/{{num}}", response_model=Envelope[Article],
             summary="Article d'un texte en vigueur à une date")
    def get_article_at(cid: str, num: str, at: DateParam = None):
        return found(store.article_at(cid, num, at), "Article en vigueur à cette date")

    @app.get(f"{PREFIX}/texts/{{cid}}/articles/{{num}}/history", response_model=Envelope[list[ArticleVersion]],
             summary="Toutes les versions d'un article, de la plus ancienne à la plus récente")
    def get_article_history(cid: str, num: str):
        versions = store.article_history(cid, num)
        if not versions:
            raise HTTPException(404, "Article introuvable.")
        return envelope([asdict(v) for v in versions])

    # Texts

    @app.get(f"{PREFIX}/texts/{{cid}}", response_model=Envelope[Text],
             summary="Version d'un texte (LEGITEXT…, JORFTEXT…) en vigueur à une date")
    def get_text_at(cid: str, at: DateParam = None):
        return found(store.text_at(cid, at), "Texte en vigueur à cette date")

    @app.get(f"{PREFIX}/text-versions/{{text_id}}", response_model=Envelope[Text],
             summary="Version de texte par identifiant (LEGITEXT…)")
    def get_text_version(text_id: str):
        return found(store.text_version(text_id), "Version de texte")

    @app.get(f"{PREFIX}/texts/{{cid}}/toc", response_model=Envelope[list[TocEntry]],
             summary="Sommaire d'un texte à une date, un niveau à la fois")
    def get_toc(
        cid: str,
        at: DateParam = None,
        parent: Annotated[str | None, Query(description="Section LEGISCTA… (défaut : premier niveau).")] = None,
    ):
        return envelope([asdict(e) for e in store.toc(cid, parent, at)])

    @app.get(f"{PREFIX}/codes", response_model=Envelope[list[Text]],
             summary="Liste de tous les codes, quel que soit leur état, triés par titre")
    def get_codes():
        return envelope([asdict(t) for t in store.codes()])

    # Sections

    @app.get(f"{PREFIX}/sections/{{section_id}}", response_model=Envelope[Section],
             summary="Section (LEGISCTA…) à une date, avec ses sections parentes (du premier niveau au parent direct)")
    def get_section(section_id: str, at: DateParam = None):
        return found(store.section(section_id, at), "Section en vigueur à cette date")

    # Links

    @app.get(f"{PREFIX}/links/{{object_id}}", response_model=Envelope[list[Link]],
             summary="Liens d'un article ou d'une version de texte (cite, crée, modifie, abroge…)")
    def get_links(object_id: str):
        return envelope([asdict(l) for l in store.links(object_id)])

    # Full-text search

    Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]
    Offset = Annotated[int, Query(ge=0)]
    Q = Annotated[str, Query(min_length=1, description='Mots ou "expressions", tous requis.')]

    @app.get(f"{PREFIX}/search/articles", response_model=Envelope[list[ArticleHit]],
             summary="Recherche plein texte dans les articles")
    def search_articles(q: Q, cid: str | None = None, state: str | None = None, at: SearchDateParam = None,
                        limit: Limit = 20, offset: Offset = 0):
        return envelope([asdict(h) for h in store.search_articles(q, cid, state, at, limit, offset)])

    @app.get(f"{PREFIX}/search/texts", response_model=Envelope[list[TextHit]],
             summary="Recherche plein texte dans les titres des textes")
    def search_texts(q: Q, nature: str | None = None, state: str | None = None, at: SearchDateParam = None,
                     limit: Limit = 20, offset: Offset = 0):
        return envelope([asdict(h) for h in store.search_texts(q, nature, state, at, limit, offset)])

    app.router.routes.extend(mcp_routes(mcp, host))
    mount_web(app)
    return app
