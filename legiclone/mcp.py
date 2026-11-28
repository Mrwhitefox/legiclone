"""MCP server: a thin adapter over the core, served over HTTP in the API's process (ADR 0003).

The tools mirror the REST API. Every result is an envelope carrying the DILA source and the corpus
date; errors quote them too. Texts are plain text (`legiclone.text`), ready for a model.
"""

from dataclasses import asdict
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, ValidationError

from legiclone.models import Article, ArticleHit, ArticleVersion, Link, Section, Text, TextHit, TocEntry
from legiclone.store.legi import MAX_LIMIT, SearchUnavailable

INSTRUCTIONS = """\
LegiClone : miroir hors ligne du fonds LEGI de la DILA (droit français consolidé, open data Légifrance).
Lecture seule. Chaque résultat indique la source et la date du corpus : cite-les avec l'identifiant DILA
(LEGIARTI…, LEGITEXT…, LEGISCTA…), l'état et les dates de vigueur de chaque article.
Les codes et les textes sont désignés par leur identifiant `cid` (LEGITEXT… pour un code, JORFTEXT… sinon) :
`list_codes` ou `search_texts` permettent de le trouver. Sans date, les outils « à une date » prennent
la date du jour. `valid_until` vide signifie : sans date de fin de vigueur."""

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

Date = Annotated[
    str | None,
    Field(description="Date de vigueur AAAA-MM-JJ (défaut : aujourd'hui).", pattern=r"^\d{4}-\d{2}-\d{2}$"),
]
SearchDate = Annotated[
    str | None,
    Field(description="Ne garder que les versions en vigueur à cette date AAAA-MM-JJ.",
          pattern=r"^\d{4}-\d{2}-\d{2}$"),
]
Cid = Annotated[str, Field(description="Identifiant du texte : LEGITEXT… pour un code, JORFTEXT… sinon.")]
Num = Annotated[str, Field(description="Numéro de l'article, tel qu'écrit dans le texte (ex. « 1240 », « L. 121-1 »).")]
Query = Annotated[str, Field(min_length=1, description='Mots ou "expressions", tous requis.')]
State = Annotated[str | None, Field(description="État DILA : VIGUEUR, MODIFIE, ABROGE…")]
Limit = Annotated[int, Field(ge=1, le=MAX_LIMIT, description="Nombre maximal de résultats.")]
Offset = Annotated[int, Field(ge=0, description="Nombre de résultats à sauter (pagination).")]


class Envelope[T](BaseModel):
    source: str
    corpus_date: str
    data: T


class Corpus(BaseModel):
    fonds: str
    last_update: str
    search_available: bool


class _Server(MCPServer):
    """An MCPServer whose expected errors (unknown tool, invalid arguments) quote the source too."""

    def __init__(self, source, **kwargs):
        super().__init__(**kwargs)
        self.source = source

    def error(self, message):
        return ToolError(f"{message} (source : {self.source})")

    async def call_tool(self, name, arguments, context=None):
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as e:
            if isinstance(e, UnexpectedToolError) or self.source in str(e):
                raise
            if isinstance(e.__cause__, ValidationError):
                details = "; ".join(f"{err['loc'][-1]} : {err['msg']}" for err in e.__cause__.errors())
                raise self.error(f"Paramètre invalide ({details}).") from e
            raise self.error(str(e)) from e


def create_mcp(store):
    """The MCP server over `store` (LegiStore)."""
    corpus = store.corpus
    mcp = _Server(corpus.source, name="LegiClone", version="0.0.0", instructions=INSTRUCTIONS)

    def envelope(data: Any):
        return {"source": corpus.source, "corpus_date": corpus.corpus_date, "data": data}

    def fail(message):
        raise mcp.error(message)

    def found(obj, what):
        if obj is None:
            fail(f"{what} introuvable.")
        return envelope(asdict(obj))

    def call(fn, *args):
        """Core errors (invalid date, search unavailable) become tool errors."""
        try:
            return fn(*args)
        except SearchUnavailable as e:
            fail(f"Recherche indisponible : {e}")
        except ValueError as e:
            fail(str(e))

    tool = mcp.tool

    @tool(annotations=READ_ONLY)
    def corpus_info() -> Envelope[Corpus]:
        """Corpus chargé : fonds, date de la dernière mise à jour DILA, disponibilité de la recherche."""
        return envelope({"fonds": corpus.fonds, "last_update": corpus.last_update,
                         "search_available": store.search_available})

    # Articles

    @tool(annotations=READ_ONLY)
    def get_article_at(cid: Cid, num: Num, date: Date = None) -> Envelope[Article]:
        """Texte d'un article d'un code ou d'un texte, dans sa version en vigueur à une date."""
        return found(call(store.article_at, cid, num, date), "Article en vigueur à cette date")

    @tool(annotations=READ_ONLY)
    def get_article(article_id: Annotated[str, Field(description="Identifiant LEGIARTI…")]) -> Envelope[Article]:
        """Une version d'article par son identifiant LEGIARTI…, quelle que soit sa date de vigueur."""
        return found(store.article(article_id), "Article")

    @tool(annotations=READ_ONLY)
    def get_article_history(cid: Cid, num: Num) -> Envelope[list[ArticleVersion]]:
        """Toutes les versions d'un article, de la plus ancienne à la plus récente (sans leur texte)."""
        versions = store.article_history(cid, num)
        if not versions:
            fail("Article introuvable.")
        return envelope([asdict(v) for v in versions])

    # Texts

    @tool(annotations=READ_ONLY)
    def list_codes() -> Envelope[list[Text]]:
        """Liste de tous les codes, quel que soit leur état, triés par titre."""
        return envelope([asdict(t) for t in store.codes()])

    @tool(annotations=READ_ONLY)
    def get_text(cid: Cid, date: Date = None) -> Envelope[Text]:
        """Métadonnées d'un texte (titre, nature, NOR, dates) dans sa version en vigueur à une date."""
        return found(call(store.text_at, cid, date), "Texte en vigueur à cette date")

    @tool(annotations=READ_ONLY)
    def get_toc(
        cid: Cid,
        parent: Annotated[str | None, Field(description="Section LEGISCTA… à déplier (défaut : premier niveau).")]
        = None,
        date: Date = None,
    ) -> Envelope[list[TocEntry]]:
        """Sommaire d'un texte à une date, un niveau à la fois : sections (LEGISCTA…) et articles (LEGIARTI…)."""
        return envelope([asdict(e) for e in call(store.toc, cid, parent, date)])

    @tool(annotations=READ_ONLY)
    def get_section(
        section_id: Annotated[str, Field(description="Identifiant LEGISCTA…")], date: Date = None,
    ) -> Envelope[Section]:
        """Une section à une date, avec ses sections parentes (du premier niveau au parent direct)."""
        return found(call(store.section, section_id, date), "Section en vigueur à cette date")

    # Links

    @tool(annotations=READ_ONLY)
    def get_links(
        object_id: Annotated[str, Field(description="Identifiant LEGIARTI… ou LEGITEXT… (version de texte).")],
    ) -> Envelope[list[Link]]:
        """Liens d'un article ou d'un texte : ce qu'il cite, crée, modifie ou abroge (`source`),
        et ce qui le cite, le crée, le modifie ou l'abroge (`cible`)."""
        return envelope([asdict(l) for l in store.links(object_id)])

    # Full-text search

    @tool(annotations=READ_ONLY)
    def search_articles(query: Query, cid: Cid | None = None, state: State = None, date: SearchDate = None,
                        limit: Limit = 20, offset: Offset = 0) -> Envelope[list[ArticleHit]]:
        """Recherche plein texte dans les articles, les plus pertinents d'abord.
        L'extrait encadre les termes trouvés par `**`."""
        return envelope([asdict(h) for h in call(store.search_articles, query, cid, state, date, limit, offset)])

    @tool(annotations=READ_ONLY)
    def search_texts(query: Query,
                     nature: Annotated[str | None, Field(description="Nature DILA : CODE, LOI, DECRET…")] = None,
                     state: State = None, date: SearchDate = None,
                     limit: Limit = 20, offset: Offset = 0) -> Envelope[list[TextHit]]:
        """Recherche plein texte dans les titres des textes (codes, lois, décrets…)."""
        return envelope([asdict(h) for h in call(store.search_texts, query, nature, state, date, limit, offset)])

    return mcp


def mcp_routes(mcp, host="127.0.0.1"):
    """The route serving `mcp` over Streamable HTTP at `/mcp`, to add to the API app (no auth, no middleware).

    Stateless JSON mode: one read-only request, one response, no session to keep.
    On a loopback address, the SDK checks `Host` and `Origin` (DNS rebinding). On another address
    (Docker), access control belongs to the network (docs/VISION.md).
    """
    security = None if host in ("127.0.0.1", "localhost", "::1") else TransportSecuritySettings(
        enable_dns_rebinding_protection=False)
    app = mcp.streamable_http_app(streamable_http_path="/mcp", stateless_http=True, json_response=True,
                                  transport_security=security, host=host)
    return app.routes
