"""REST API: a thin FastAPI adapter over the core (ADR 0003), with the MCP server (`legiclone.mcp`) at `/mcp`.

Each fonds has its routes under `/api/<fonds>/` (ADR 0008). Every response, errors included, quotes the fonds,
the DILA source and the corpus date of that fonds; responses about several fonds quote each of them.
The web pages (`legiclone.web`) are served by the same app; outside `/api`, errors are HTML pages.
No interactive documentation: Swagger UI and ReDoc would load their assets from a CDN. The OpenAPI
schema stays available at `/api/openapi.json`.
"""

from dataclasses import asdict
from typing import Annotated, Literal

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from legiclone.mcp import create_mcp, mcp_routes
from legiclone.models import (
    Article, ArticleHit, ArticleVersion, Decision, DecisionFilters, DecisionHit, Document, Journal, Link, PublishedArticle,
    PublishedArticleHit, PublishedSection, PublishedText, PublishedTextHit, PublishedTocEntry, Section, Text, TextHit,
    TocEntry,
)
from legiclone.store.decisions import NATURE_HELP
from legiclone.store.legi import MAX_LIMIT, SearchUnavailable
from legiclone.store.search import SORTS, VALIDITIES
from legiclone.web import mount_web, render_error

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
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
Sort = Annotated[
    Literal[*SORTS],
    Query(description="Ordre : `relevance` (pertinence), `date_desc` (le plus récent d'abord) ou `date_asc`. "
                      "Le tri par date classe toutes les correspondances : restreindre la recherche l'accélère."),
]
Validity = Annotated[
    Literal[*VALIDITIES] | None,
    Query(description="`in_force` : en vigueur à `date` ; `repealed` : plus en vigueur (abrogé, périmé, annulé…) "
                      "à `date`, les anciennes versions modifiées sont exclues ; `all` : toutes les versions. "
                      "Défaut : `in_force` sans `date` ni `state` ; sinon toutes les versions, ou celles en vigueur "
                      "à `date`."),
]


def date_range(what):
    """`date_from` and `date_to` query parameters, on `what` (a date described in French)."""
    return (Annotated[str | None, Query(description=f"Début de période (incluse) `AAAA-MM-JJ` : {what}.",
                                        pattern=DATE_PATTERN)],
            Annotated[str | None, Query(description=f"Fin de période (incluse) `AAAA-MM-JJ` : {what}.",
                                        pattern=DATE_PATTERN)])


def legi_validity(validity, at, state):
    """`validity` of a LEGI search: `in_force` unless a date or a state is given (ADR 0012)."""
    return "in_force" if validity is None and at is None and state is None else validity


class Envelope[T](BaseModel):
    fonds: str
    source: str
    corpus_date: str
    data: T


class CorpusRef(BaseModel):
    fonds: str
    source: str
    corpus_date: str


class Error(BaseModel):
    """Error under `/api/<fonds>/`: `fonds`, `source`, `corpus_date`. Elsewhere: `corpora`, one per fonds loaded."""

    fonds: str | None = None
    source: str | None = None
    corpus_date: str | None = None
    corpora: list[CorpusRef] | None = None
    error: str


class Corpus(BaseModel):
    fonds: str
    last_update: str
    corpus_date: str
    source: str
    search_available: bool


class Corpora(BaseModel):
    data: list[Corpus]


def _corpus_ref(corpus):
    return {"fonds": corpus.fonds, "source": corpus.source, "corpus_date": corpus.corpus_date}


def _corpus(store):
    c = store.corpus
    return {**_corpus_ref(c), "last_update": c.last_update, "search_available": store.search_available}


def _envelope(store, data):
    return {**_corpus_ref(store.corpus), "data": data}


def create_app(library, host="127.0.0.1"):
    """The API over the fonds of `library` (legiclone.store.Library), which the app closes on shutdown.

    The MCP server is served at `/mcp`. `host` is the address served (see `mcp_routes`).
    """
    mcp = create_mcp(library)

    def store_of(path):
        """The store of the fonds whose API `path` belongs to (`/api/<fonds>/…`), or None."""
        parts = path.split("/")
        return library.get(parts[2]) if len(parts) > 2 and parts[1] == "api" else None

    def error(status, message, request):
        if not request.url.path.startswith("/api"):
            return render_error(request, status, message)
        if store := store_of(request.url.path):
            body = {**_corpus_ref(store.corpus), "error": message}
        else:
            body = {"corpora": [_corpus_ref(c) for c in library.corpora()], "error": message}
        return JSONResponse(body, status_code=status)

    async def lifespan(app):
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            library.close()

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
    app.state.library = library
    app.state.mcp = mcp  # its tools are listed on the help page (/aide/mcp)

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

    # Common to every fonds

    @app.get("/api/corpus", response_model=Corpora, summary="Fonds chargés, avec la date de leur corpus")
    def get_corpora():
        return {"data": [_corpus(s) for s in library.stores()]}

    @app.get("/api/{fonds}/documents/{document_id}", response_model=Envelope[Document],
             summary="Résumé commun d'un document par identifiant DILA (LEGIARTI…, LEGITEXT…, JORFTEXT…, CONSTEXT…, JURITEXT…)")
    def get_document(fonds: str, document_id: str):
        store = library.get(fonds)
        if store is None:
            raise HTTPException(404, f"Fonds {fonds.upper()} non chargé.")
        doc = store.document(document_id)
        if doc is None:
            raise HTTPException(404, "Document introuvable.")
        return _envelope(store, asdict(doc))

    if legi := library.get("legi"):
        app.include_router(legi_router(legi), prefix="/api/legi")
    if jorf := library.get("jorf"):
        app.include_router(jorf_router(jorf), prefix="/api/jorf")
    for store in library.stores():
        if store.kind == "decisions":
            app.include_router(decisions_router(store), prefix=f"/api/{store.corpus.key}")

    app.router.routes.extend(mcp_routes(mcp, host))
    mount_web(app)
    return app


def legi_router(store):
    """Routes of the LEGI fonds (versioned texts), to mount under `/api/legi`."""
    r = APIRouter()

    def envelope(data):
        return _envelope(store, data)

    def found(obj, what):
        if obj is None:
            raise HTTPException(404, f"{what} introuvable.")
        return envelope(asdict(obj))

    # Corpus

    @r.get("/corpus", response_model=Envelope[Corpus], summary="Corpus LEGI chargé")
    def get_corpus():
        return envelope(_corpus(store))

    # Articles

    @r.get("/articles/{article_id}", response_model=Envelope[Article],
           summary="Version d'article par identifiant (LEGIARTI…)")
    def get_article(article_id: str):
        return found(store.article(article_id), "Article")

    @r.get("/texts/{cid}/articles/{num}", response_model=Envelope[Article],
           summary="Article d'un texte en vigueur à une date")
    def get_article_at(cid: str, num: str, at: DateParam = None):
        return found(store.article_at(cid, num, at), "Article en vigueur à cette date")

    @r.get("/texts/{cid}/articles/{num}/history", response_model=Envelope[list[ArticleVersion]],
           summary="Toutes les versions d'un article, de la plus ancienne à la plus récente")
    def get_article_history(cid: str, num: str):
        versions = store.article_history(cid, num)
        if not versions:
            raise HTTPException(404, "Article introuvable.")
        return envelope([asdict(v) for v in versions])

    # Texts

    @r.get("/texts/{cid}", response_model=Envelope[Text],
           summary="Version d'un texte (LEGITEXT…, JORFTEXT…) en vigueur à une date")
    def get_text_at(cid: str, at: DateParam = None):
        return found(store.text_at(cid, at), "Texte en vigueur à cette date")

    @r.get("/text-versions/{text_id}", response_model=Envelope[Text],
           summary="Version de texte par identifiant (LEGITEXT…)")
    def get_text_version(text_id: str):
        return found(store.text_version(text_id), "Version de texte")

    @r.get("/texts/{cid}/toc", response_model=Envelope[list[TocEntry]],
           summary="Sommaire d'un texte à une date, un niveau à la fois")
    def get_toc(
        cid: str,
        at: DateParam = None,
        parent: Annotated[str | None, Query(description="Section LEGISCTA… (défaut : premier niveau).")] = None,
    ):
        return envelope([asdict(e) for e in store.toc(cid, parent, at)])

    @r.get("/codes", response_model=Envelope[list[Text]],
           summary="Liste de tous les codes, quel que soit leur état, triés par titre")
    def get_codes():
        return envelope([asdict(t) for t in store.codes()])

    # Sections

    @r.get("/sections/{section_id}", response_model=Envelope[Section],
           summary="Section (LEGISCTA…) à une date, avec ses sections parentes (du premier niveau au parent direct)")
    def get_section(section_id: str, at: DateParam = None):
        return found(store.section(section_id, at), "Section en vigueur à cette date")

    # Links

    @r.get("/links/{object_id}", response_model=Envelope[list[Link]],
           summary="Liens d'un article ou d'une version de texte (cite, crée, modifie, abroge…)")
    def get_links(object_id: str):
        return envelope([asdict(l) for l in store.links(object_id)])

    # Full-text search

    Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]
    Offset = Annotated[int, Query(ge=0)]
    Q = Annotated[str, Query(min_length=1, description='Mots ou "expressions", tous requis.')]
    ArticleFrom, ArticleTo = date_range("date d'entrée en vigueur de la version de l'article")
    TextFrom, TextTo = date_range("date du texte")

    @r.get("/search/articles", response_model=Envelope[list[ArticleHit]],
           summary="Recherche plein texte dans les articles")
    def search_articles(q: Q, cid: str | None = None, state: str | None = None, at: SearchDateParam = None,
                        nature: Annotated[str | None, Query(description="Nature DILA du texte de l'article : "
                                                            "CODE, LOI, DECRET…")] = None,
                        validity: Validity = None, date_from: ArticleFrom = None, date_to: ArticleTo = None,
                        sort: Sort = "relevance", limit: Limit = 20, offset: Offset = 0):
        return envelope([asdict(h) for h in store.search_articles(
            q, cid, state, at, limit, offset, nature=nature, validity=legi_validity(validity, at, state),
            date_from=date_from, date_to=date_to, sort=sort)])

    @r.get("/search/texts", response_model=Envelope[list[TextHit]],
           summary="Recherche plein texte dans les titres des textes")
    def search_texts(q: Q, nature: str | None = None, state: str | None = None, at: SearchDateParam = None,
                     validity: Validity = None, date_from: TextFrom = None, date_to: TextTo = None,
                     sort: Sort = "relevance", limit: Limit = 20, offset: Offset = 0):
        return envelope([asdict(h) for h in store.search_texts(
            q, nature, state, at, limit, offset, validity=legi_validity(validity, at, state),
            date_from=date_from, date_to=date_to, sort=sort)])

    return r


def decisions_router(store):
    """Routes of a fonds of decisions (CONSTIT, CASS, JADE), to mount under `/api/<fonds>`.

    A decision has a decision date, neither state nor validity dates (ADR 0005).
    """
    r = APIRouter()
    fonds = store.corpus.fonds
    Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]
    Offset = Annotated[int, Query(ge=0)]
    Nature = Annotated[str | None, Query(description=NATURE_HELP)]
    DateFrom, DateTo = date_range("date de la décision")

    def envelope(data):
        return _envelope(store, data)

    @r.get("/corpus", response_model=Envelope[Corpus], summary=f"Corpus {fonds} chargé")
    def get_corpus():
        return envelope(_corpus(store))

    @r.get("/decisions/{decision_id}", response_model=Envelope[Decision],
           summary="Décision par identifiant DILA (CONSTEXT…, JURITEXT…, CETATEXT…)")
    def get_decision(decision_id: str):
        decision = store.decision(decision_id)
        if decision is None:
            raise HTTPException(404, "Décision introuvable.")
        return envelope(asdict(decision))

    @r.get("/decisions", response_model=Envelope[list[DecisionHit]],
           summary="Décisions par numéro (« 2010-1 QPC », pourvoi « 07-21.881 », ECLI), "
                   "ou les plus récentes sans numéro")
    def get_decisions(
        number: Annotated[str | None, Query(alias="numero", description="Numéro de la décision, nature facultative "
                                            "(CASS : pourvoi, ECLI ou registre ; JADE : n° de requête ou ECLI). "
                                            "Un numéro n'est pas unique : la réponse peut en contenir plusieurs.")]
        = None,
        nature: Nature = None, limit: Limit = 20, offset: Offset = 0,
    ):
        if number:
            hits = store.decisions_by_number(number, nature)
        else:
            hits = store.recent(nature, limit, offset)
        return envelope([asdict(h) for h in hits])

    @r.get("/filters", response_model=Envelope[DecisionFilters],
           summary="Valeurs des filtres de la recherche : natures, juridictions, formations")
    def get_filters():
        return envelope(asdict(store.filter_values()))

    @r.get("/search", response_model=Envelope[list[DecisionHit]],
           summary="Recherche plein texte dans les décisions (titre et texte)")
    def search(q: Annotated[str, Query(min_length=1, description='Mots ou "expressions", tous requis.')],
               nature: Nature = None, date_from: DateFrom = None, date_to: DateTo = None,
               court: Annotated[str | None, Query(description="Juridiction exacte (JADE, CASS) ; "
                                                  "valeurs : `/filters`.")] = None,
               formation: Annotated[str | None, Query(description="Formation exacte (JADE, CASS) ; valeurs : `/filters`.")] = None,
               sort: Sort = "relevance", limit: Limit = 20, offset: Offset = 0):
        return envelope([asdict(h) for h in store.search(
            q, nature, limit, offset, sort=sort, date_from=date_from, date_to=date_to, court=court,
            formation=formation)])

    return r


def jorf_router(store):
    """Routes of the JORF fonds (published texts), to mount under `/api/jorf`.

    A published text has a publication date, neither state nor validity dates (ADR 0009). The state of its
    consolidated version is read in LEGI when loaded (`legi`, with `legi_corpus_date`).
    """
    r = APIRouter()
    Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]
    Offset = Annotated[int, Query(ge=0)]
    Q = Annotated[str, Query(min_length=1, description='Mots ou "expressions", tous requis.')]
    Nature = Annotated[str | None, Query(description="Nature DILA du texte : LOI, DECRET, ARRETE, AVIS…")]
    DateFrom, DateTo = date_range("date de publication au JO")
    PubDate = Annotated[str | None, Query(alias="date", description="Date de publication `AAAA-MM-JJ`.",
                                          pattern=r"^\d{4}-\d{2}-\d{2}$")]

    def envelope(data):
        return _envelope(store, data)

    def found(obj, what):
        if obj is None:
            raise HTTPException(404, f"{what} introuvable.")
        return envelope(asdict(obj))

    @r.get("/corpus", response_model=Envelope[Corpus], summary="Corpus JORF chargé")
    def get_corpus():
        return envelope(_corpus(store))

    # Texts

    @r.get("/texts", response_model=Envelope[list[PublishedTextHit]],
           summary="Textes par NOR, numéro, nature ou date de publication, les plus récents d'abord")
    def find_texts(nor: str | None = None, num: str | None = None, nature: Nature = None, date: PubDate = None,
                   limit: Limit = 20, offset: Offset = 0):
        return envelope([asdict(h) for h in store.find_texts(nor, num, nature, date, limit, offset)])

    @r.get("/texts/{text_id}", response_model=Envelope[PublishedText],
           summary="Texte publié au JO par identifiant (JORFTEXT…), avec sa version consolidée LEGI")
    def get_text(text_id: str):
        return found(store.text(text_id), "Texte")

    @r.get("/texts/{text_id}/toc", response_model=Envelope[list[PublishedTocEntry]],
           summary="Sommaire d'un texte, un niveau à la fois")
    def get_toc(text_id: str, parent: Annotated[str | None, Query(
            description="Section JORFSCTA… (défaut : premier niveau).")] = None):
        return envelope([asdict(e) for e in store.toc(text_id, parent)])

    @r.get("/texts/{text_id}/articles", response_model=Envelope[list[PublishedArticle]],
           summary="Articles d'un texte (ou d'une de ses sections), dans l'ordre de lecture")
    def get_text_articles(text_id: str, section: str | None = None, limit: Limit = MAX_LIMIT, offset: Offset = 0):
        return envelope([asdict(a) for a in store.text_articles(text_id, section, limit, offset)])

    @r.get("/articles/{article_id}", response_model=Envelope[PublishedArticle],
           summary="Article par identifiant (JORFARTI…)")
    def get_article(article_id: str):
        return found(store.article(article_id), "Article")

    @r.get("/sections/{section_id}", response_model=Envelope[PublishedSection],
           summary="Section (JORFSCTA…) avec ses sections parentes")
    def get_section(section_id: str):
        return found(store.section(section_id), "Section")

    @r.get("/links/{text_id}", response_model=Envelope[list[Link]],
           summary="Liens déclarés par un texte (cite, modifie, abroge, codifié par…)")
    def get_links(text_id: str):
        return envelope([asdict(l) for l in store.links(text_id)])

    # Journal officiel

    @r.get("/journals", response_model=Envelope[list[Journal]],
           summary="Numéros du Journal officiel, les plus récents d'abord (sans sommaire)")
    def get_journals(date: PubDate = None, limit: Limit = 20, offset: Offset = 0):
        return envelope([asdict(j) for j in store.journals(date, limit, offset)])

    @r.get("/journals/{journal_id}", response_model=Envelope[Journal],
           summary="Numéro du Journal officiel (JORFCONT…) avec son sommaire")
    def get_journal(journal_id: str):
        return found(store.journal(journal_id), "Journal officiel")

    # Full-text search

    @r.get("/search/texts", response_model=Envelope[list[PublishedTextHit]],
           summary="Recherche plein texte dans les titres et notices des textes")
    def search_texts(q: Q, nature: Nature = None, date_from: DateFrom = None, date_to: DateTo = None,
                     sort: Sort = "relevance", limit: Limit = 20, offset: Offset = 0):
        return envelope([asdict(h) for h in store.search_texts(
            q, nature, limit, offset, date_from=date_from, date_to=date_to, sort=sort)])

    @r.get("/search/articles", response_model=Envelope[list[PublishedArticleHit]],
           summary="Recherche plein texte dans les articles")
    def search_articles(q: Q, cid: str | None = None, nature: Nature = None, date_from: DateFrom = None,
                        date_to: DateTo = None, sort: Sort = "relevance", limit: Limit = 20, offset: Offset = 0):
        return envelope([asdict(h) for h in store.search_articles(
            q, cid, nature, limit, offset, date_from=date_from, date_to=date_to, sort=sort)])

    return r
