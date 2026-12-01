"""MCP server: a thin adapter over the core, served over HTTP in the API's process (ADR 0003).

The tools mirror the REST API. Every result is an envelope carrying the fonds, the DILA source and the
corpus date of that fonds; errors quote the source too. Texts are plain text (`legiclone.text`), ready for a model.
"""

from dataclasses import asdict
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, ValidationError

from legiclone.models import (
    Article, ArticleHit, ArticleVersion, Decision, DecisionFilters, DecisionHit, Document, Journal, Link, PublishedArticle,
    PublishedArticleHit, PublishedText, PublishedTextHit, PublishedTocEntry, Section, Text, TextHit, TocEntry,
)
from legiclone.store.decisions import NATURE_HELP
from legiclone.store.legi import MAX_LIMIT, SearchUnavailable
from legiclone.store.search import SORTS, VALIDITIES

INSTRUCTIONS = """\
Lexpresso : miroir hors ligne des fonds open data de la DILA (Légifrance). Lecture seule.
Fonds chargés : {fonds}. Chaque fonds a sa propre date de corpus (`corpus_info`).
Chaque résultat indique le fonds, la source et la date du corpus de ce fonds : cite-les avec l'identifiant DILA.
`get_document` donne le résumé de n'importe quel document d'un fonds par son identifiant."""

LEGI_INSTRUCTIONS = """\
Fonds LEGI (droit français consolidé) : cite l'identifiant DILA
(LEGIARTI…, LEGITEXT…, LEGISCTA…), l'état et les dates de vigueur de chaque article.
Les codes et les textes sont désignés par leur identifiant `cid` (LEGITEXT… pour un code, JORFTEXT… sinon) :
`list_codes` ou `search_texts` permettent de le trouver. Sans date, les outils « à une date » prennent
la date du jour. `valid_until` vide signifie : sans date de fin de vigueur."""

JORF_INSTRUCTIONS = """\
Fonds JORF (textes publiés au Journal officiel) : cite l'identifiant DILA (JORFTEXT…, JORFARTI…, JORFCONT…)
et la date de publication. Un texte JORF n'a qu'une version, celle publiée : ni état ni dates de vigueur.
Pour le droit en vigueur, suivre `legi` (version consolidée LEGITEXT…/LEGIARTI…) : son état et ses dates
ne sont donnés que si `in_legi` est vrai, et valent à la date du corpus LEGI (`legi_corpus_date`).
`find_jorf_texts` trouve un texte par NOR, numéro ou date de publication ; `get_journal` donne le sommaire d'un JO."""

DECISIONS_INSTRUCTIONS = """\
Décisions ({fonds}) : cite l'identifiant DILA (CONSTEXT…, JURITEXT…, CETATEXT…), le numéro (pourvoi, requête),
la juridiction et la date de la décision.
Une décision n'a ni état ni dates de vigueur. Un numéro n'est pas unique : `find_decisions` peut renvoyer
plusieurs décisions (natures différentes, republications, pourvoi jugé deux fois) ; `get_decision` donne
le texte par identifiant. CASS : `find_decisions` prend un numéro de pourvoi (« 07-21.881 »), un ECLI
ou un numéro de registre. JADE (juridiction administrative) : `find_decisions` prend un numéro de requête
(« 519471 », « 26NT02677 ») ou un ECLI ; le paramètre `nature` y filtre le degré (CE, CAA, TA, TC).
Certaines décisions JADE anciennes ont une date inconnue (`date` vide)."""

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
Sort = Annotated[Literal[*SORTS], Field(
    description="Ordre : `relevance` (pertinence), `date_desc` (le plus récent d'abord) ou `date_asc`. "
                "Le tri par date classe toutes les correspondances : restreindre la recherche l'accélère.")]
Validity = Annotated[Literal[*VALIDITIES] | None, Field(
    description="`in_force` : en vigueur à `date` ; `repealed` : plus en vigueur à `date` (abrogé, périmé, annulé…), "
                "les anciennes versions simplement modifiées sont exclues ; `all` : toutes les versions. "
                "Défaut : `in_force` sans `date` ni `state` ; sinon toutes les versions, ou celles en vigueur à `date`.")]


def legi_validity(validity, date, state):
    """`validity` of a LEGI search: `in_force` unless a date or a state is given (ADR 0012)."""
    return "in_force" if validity is None and date is None and state is None else validity


def date_range(what):
    """`date_from` and `date_to` parameters, on `what` (a date described in French)."""
    return (Annotated[str | None, Field(description=f"Début de période (incluse) AAAA-MM-JJ : {what}.",
                                        pattern=r"^\d{4}-\d{2}-\d{2}$")],
            Annotated[str | None, Field(description=f"Fin de période (incluse) AAAA-MM-JJ : {what}.",
                                        pattern=r"^\d{4}-\d{2}-\d{2}$")])


Limit = Annotated[int, Field(ge=1, le=MAX_LIMIT, description="Nombre maximal de résultats.")]
Offset = Annotated[int, Field(ge=0, description="Nombre de résultats à sauter (pagination).")]


class Envelope[T](BaseModel):
    fonds: str
    source: str
    corpus_date: str
    data: T


class Corpus(BaseModel):
    fonds: str
    last_update: str
    corpus_date: str
    source: str
    search_available: bool


class Corpora(BaseModel):
    data: list[Corpus]


class _Server(MCPServer):
    """An MCPServer whose expected errors (unknown tool, invalid arguments) quote the sources too.

    Errors of a fonds' tool quote the source of that fonds; other errors quote every source loaded.
    """

    def __init__(self, sources, **kwargs):
        super().__init__(**kwargs)
        self.sources = sources

    def error(self, message, source=None):
        return ToolError(f"{message} (source : {source or ' ; '.join(self.sources)})")

    async def call_tool(self, name, arguments, context=None):
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as e:
            if isinstance(e, UnexpectedToolError) or any(s in str(e) for s in self.sources):
                raise
            if isinstance(e.__cause__, ValidationError):
                details = "; ".join(f"{err['loc'][-1]} : {err['msg']}" for err in e.__cause__.errors())
                raise self.error(f"Paramètre invalide ({details}).") from e
            raise self.error(str(e)) from e


def _envelope(store, data: Any):
    c = store.corpus
    return {"fonds": c.fonds, "source": c.source, "corpus_date": c.corpus_date, "data": data}


def create_mcp(library):
    """The MCP server over the fonds of `library` (legiclone.store.Library)."""
    corpora = library.corpora()
    instructions = INSTRUCTIONS.format(fonds=", ".join(c.fonds for c in corpora))
    if library.get("legi"):
        instructions += "\n\n" + LEGI_INSTRUCTIONS
    if library.get("jorf"):
        instructions += "\n\n" + JORF_INSTRUCTIONS
    if decision_fonds := [s.corpus.fonds for s in library.stores() if s.kind == "decisions"]:
        instructions += "\n\n" + DECISIONS_INSTRUCTIONS.format(fonds=", ".join(decision_fonds))
    mcp = _Server([c.source for c in corpora], name="Lexpresso", version="0.0.0", instructions=instructions)
    tool = mcp.tool

    @tool(annotations=READ_ONLY)
    def corpus_info() -> Corpora:
        """Fonds chargés : pour chacun, source, date du corpus (dernière mise à jour DILA)
        et disponibilité de la recherche."""
        return {"data": [{"fonds": s.corpus.fonds, "last_update": s.corpus.last_update,
                          "corpus_date": s.corpus.corpus_date, "source": s.corpus.source,
                          "search_available": s.search_available} for s in library.stores()]}

    @tool(annotations=READ_ONLY)
    def get_document(
        fonds: Annotated[str, Field(description=f"Fonds : {', '.join(c.fonds for c in corpora)}.")],
        document_id: Annotated[str, Field(
            description="Identifiant DILA (LEGIARTI…, LEGITEXT…, JORFTEXT…, CONSTEXT…, JURITEXT…).")],
    ) -> Envelope[Document]:
        """Résumé commun d'un document par son identifiant DILA : fonds, type, titre, nature,
        date de référence, date du corpus."""
        store = library.get(fonds)
        if store is None:
            raise mcp.error(f"Fonds {fonds.upper()} non chargé.")
        doc = store.document(document_id)
        if doc is None:
            raise mcp.error("Document introuvable.", store.corpus.source)
        return _envelope(store, asdict(doc))

    if legi := library.get("legi"):
        _legi_tools(mcp, legi)
    if jorf := library.get("jorf"):
        _jorf_tools(mcp, jorf)
    if decisions := {s.corpus.key: s for s in library.stores() if s.kind == "decisions"}:
        _decision_tools(mcp, decisions)
    return mcp


def _legi_tools(mcp, store):
    """Tools of the LEGI fonds (versioned texts)."""
    source = store.corpus.source

    def envelope(data: Any):
        return _envelope(store, data)

    def fail(message):
        raise mcp.error(message, source)

    def found(obj, what):
        if obj is None:
            fail(f"{what} introuvable.")
        return envelope(asdict(obj))

    def call(fn, *args, **kwargs):
        """Core errors (invalid date, search unavailable) become tool errors."""
        try:
            return fn(*args, **kwargs)
        except SearchUnavailable as e:
            fail(f"Recherche indisponible : {e}")
        except ValueError as e:
            fail(str(e))

    tool = mcp.tool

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

    ArticleFrom, ArticleTo = date_range("date d'entrée en vigueur de la version de l'article")
    TextFrom, TextTo = date_range("date du texte")

    @tool(annotations=READ_ONLY)
    def search_articles(query: Query, cid: Cid | None = None, state: State = None, date: SearchDate = None,
                        nature: Annotated[str | None, Field(description="Nature DILA du texte de l'article : "
                                                            "CODE, LOI, DECRET…")] = None,
                        validity: Validity = None, date_from: ArticleFrom = None, date_to: ArticleTo = None,
                        sort: Sort = "relevance", limit: Limit = 20, offset: Offset = 0
                        ) -> Envelope[list[ArticleHit]]:
        """Recherche plein texte dans les articles, les plus pertinents d'abord (ou par date, `sort`).
        Sans `date` ni `state`, seules les versions en vigueur sont cherchées (`validity=all` : toutes).
        L'extrait encadre les termes trouvés par `**`."""
        return envelope([asdict(h) for h in call(
            store.search_articles, query, cid, state, date, limit, offset, nature=nature,
            validity=legi_validity(validity, date, state), date_from=date_from, date_to=date_to, sort=sort)])

    @tool(annotations=READ_ONLY)
    def search_texts(query: Query,
                     nature: Annotated[str | None, Field(description="Nature DILA : CODE, LOI, DECRET…")] = None,
                     state: State = None, date: SearchDate = None, validity: Validity = None,
                     date_from: TextFrom = None, date_to: TextTo = None, sort: Sort = "relevance",
                     limit: Limit = 20, offset: Offset = 0) -> Envelope[list[TextHit]]:
        """Recherche plein texte dans les titres des textes (codes, lois, décrets…).
        Sans `date` ni `state`, seuls les textes en vigueur sont cherchés (`validity=all` : tous)."""
        return envelope([asdict(h) for h in call(
            store.search_texts, query, nature, state, date, limit, offset,
            validity=legi_validity(validity, date, state), date_from=date_from, date_to=date_to, sort=sort)])

def _jorf_tools(mcp, store):
    """Tools of the JORF fonds (texts published in the Journal officiel, ADR 0009)."""
    source = store.corpus.source
    TextId = Annotated[str, Field(description="Identifiant du texte JORFTEXT…")]
    Nature = Annotated[str | None, Field(description="Nature DILA du texte : LOI, DECRET, ARRETE, AVIS…")]
    PubDate = Annotated[str | None, Field(description="Date de publication au JO, AAAA-MM-JJ.",
                                          pattern=r"^\d{4}-\d{2}-\d{2}$")]
    DateFrom, DateTo = date_range("date de publication au JO")

    def envelope(data: Any):
        return _envelope(store, data)

    def fail(message):
        raise mcp.error(message, source)

    def found(obj, what):
        if obj is None:
            fail(f"{what} introuvable.")
        return envelope(asdict(obj))

    def call(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except SearchUnavailable as e:
            fail(f"Recherche indisponible : {e}")
        except ValueError as e:
            fail(str(e))

    tool = mcp.tool

    @tool(annotations=READ_ONLY)
    def get_jorf_text(text_id: TextId) -> Envelope[PublishedText]:
        """Métadonnées d'un texte publié au JO (nature, NOR, signature, publication, JO, visas, signataires…)
        et sa version consolidée LEGI (`legi`), sans le texte des articles (`get_jorf_text_articles`)."""
        return found(store.text(text_id), "Texte")

    @tool(annotations=READ_ONLY)
    def get_jorf_text_articles(
        text_id: TextId,
        section_id: Annotated[str | None, Field(description="Section JORFSCTA… (défaut : tout le texte).")] = None,
        limit: Limit = MAX_LIMIT, offset: Offset = 0,
    ) -> Envelope[list[PublishedArticle]]:
        """Articles d'un texte publié au JO (ou d'une de ses sections), dans l'ordre de lecture, avec leur texte."""
        return envelope([asdict(a) for a in store.text_articles(text_id, section_id, limit, offset)])

    @tool(annotations=READ_ONLY)
    def get_jorf_toc(text_id: TextId) -> Envelope[list[PublishedTocEntry]]:
        """Sommaire complet d'un texte publié au JO : sections (JORFSCTA…) et articles (JORFARTI…), `parent` pour l'arbre."""
        def flatten(nodes):
            for node in nodes:
                yield asdict(node.entry)
                yield from flatten(node.children)

        return envelope(list(flatten(store.toc_tree(text_id))))

    @tool(annotations=READ_ONLY)
    def get_jorf_article(article_id: Annotated[str, Field(description="Identifiant JORFARTI…")]
                         ) -> Envelope[PublishedArticle]:
        """Un article publié au JO par son identifiant, avec sa version consolidée LEGI (`legi`)."""
        return found(store.article(article_id), "Article")

    @tool(annotations=READ_ONLY)
    def find_jorf_texts(
        nor: Annotated[str | None, Field(description="NOR, par ex. « RCAR2631668S ».")] = None,
        num: Annotated[str | None, Field(description="Numéro du texte, par ex. « 85-1403 ».")] = None,
        nature: Nature = None, date: PubDate = None, limit: Limit = 20, offset: Offset = 0,
    ) -> Envelope[list[PublishedTextHit]]:
        """Textes publiés au JO par NOR, numéro, nature ou date de publication (critères cumulés),
        les plus récents d'abord ; sans critère, les derniers publiés."""
        return envelope([asdict(h) for h in store.find_texts(nor, num, nature, date, limit, offset)])

    @tool(annotations=READ_ONLY)
    def get_journal(
        journal_id: Annotated[str | None, Field(description="Identifiant JORFCONT… du numéro.")] = None,
        date: PubDate = None,
    ) -> Envelope[list[Journal]]:
        """Numéro(s) du Journal officiel avec leur sommaire (rubriques et textes), par identifiant ou par date
        de publication. Sans paramètre : le plus récent."""
        if journal_id:
            journals = [store.journal(journal_id)]
            if journals[0] is None:
                fail("Journal officiel introuvable.")
        else:
            journals = [store.journal(j.id) for j in store.journals(date, limit=1 if date is None else MAX_LIMIT)]
        return envelope([asdict(j) for j in journals])

    @tool(annotations=READ_ONLY)
    def get_jorf_links(text_id: TextId) -> Envelope[list[Link]]:
        """Liens déclarés par un texte publié au JO : textes qu'il cite, modifie, abroge (`source`),
        et objets qui le modifient, l'abrogent ou le codifient (`cible`), dans JORF, LEGI ou d'autres fonds."""
        return envelope([asdict(l) for l in store.links(text_id)])

    @tool(annotations=READ_ONLY)
    def search_jorf_texts(query: Query, nature: Nature = None, date_from: DateFrom = None, date_to: DateTo = None,
                          sort: Sort = "relevance", limit: Limit = 20,
                          offset: Offset = 0) -> Envelope[list[PublishedTextHit]]:
        """Recherche plein texte dans les titres et notices des textes publiés au JO, les plus pertinents d'abord
        (ou par date de publication, `sort`)."""
        return envelope([asdict(h) for h in call(store.search_texts, query, nature, limit, offset,
                                                 date_from=date_from, date_to=date_to, sort=sort)])

    @tool(annotations=READ_ONLY)
    def search_jorf_articles(query: Query, text_id: Annotated[str | None, Field(
            description="Limiter à un texte JORFTEXT….")] = None, nature: Nature = None,
            date_from: DateFrom = None, date_to: DateTo = None, sort: Sort = "relevance",
            limit: Limit = 20, offset: Offset = 0) -> Envelope[list[PublishedArticleHit]]:
        """Recherche plein texte dans les articles publiés au JO, les plus pertinents d'abord
        (ou par date de publication, `sort`). L'extrait encadre les termes trouvés par `**`."""
        return envelope([asdict(h) for h in call(store.search_articles, query, text_id, nature, limit, offset,
                                                 date_from=date_from, date_to=date_to, sort=sort)])


def _decision_tools(mcp, stores):
    """Tools common to the fonds of decisions (CONSTIT, CASS, JADE), `stores` by key: the fonds is a parameter."""
    names = ", ".join(s.corpus.fonds for s in stores.values())
    Fonds = Annotated[str, Field(description=f"Fonds de décisions : {names}.")]
    Nature = Annotated[str | None, Field(description=NATURE_HELP)]
    DateFrom, DateTo = date_range("date de la décision")

    def store_of(fonds):
        store = stores.get(fonds.lower())
        if store is None:
            raise mcp.error(f"Pas de fonds de décisions {fonds.upper()} chargé ({names}).")
        return store

    def call(store, fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except SearchUnavailable as e:
            raise mcp.error(f"Recherche indisponible : {e}", store.corpus.source) from e
        except ValueError as e:
            raise mcp.error(str(e), store.corpus.source) from e

    tool = mcp.tool

    @tool(annotations=READ_ONLY)
    def get_decision(
        fonds: Fonds,
        decision_id: Annotated[str, Field(description="Identifiant DILA de la décision (CONSTEXT…, JURITEXT…,"
                                                      " CETATEXT…).")],
    ) -> Envelope[Decision]:
        """Texte et métadonnées d'une décision : numéro, nature, date, solution, ECLI ;
        CONSTIT : loi contrôlée ; CASS : formation, pourvois, sommaire, Bulletin, suites procédurales ;
        JADE : juridiction, degré, formation, requêtes, sommaire, Recueil Lebon, type de recours."""
        store = store_of(fonds)
        decision = store.decision(decision_id)
        if decision is None:
            raise mcp.error("Décision introuvable.", store.corpus.source)
        return _envelope(store, asdict(decision))

    @tool(annotations=READ_ONLY)
    def find_decisions(
        fonds: Fonds,
        number: Annotated[str, Field(description="CONSTIT : numéro, nature facultative (« 2010-1 », « 2010-1 QPC »,"
                                                 " « 71-44 DC »). CASS : pourvoi (« 07-21.881 »), ECLI ou registre."
                                                 " JADE : n° de requête (« 519471 », « 26NT02677 ») ou ECLI.")],
        nature: Nature = None,
    ) -> Envelope[list[DecisionHit]]:
        """Décisions portant un numéro, les plus récentes d'abord (sans leur texte). Il peut y en avoir plusieurs."""
        store = store_of(fonds)
        return _envelope(store, [asdict(h) for h in call(store, store.decisions_by_number, number, nature)])

    @tool(annotations=READ_ONLY)
    def list_decision_filters(fonds: Fonds) -> Envelope[DecisionFilters]:
        """Valeurs acceptées par les filtres `nature`, `court` et `formation` de `search_decisions` pour ce fonds
        (liste vide : filtre sans objet, par exemple `court` pour CONSTIT)."""
        store = store_of(fonds)
        return _envelope(store, asdict(store.filter_values()))

    @tool(annotations=READ_ONLY)
    def search_decisions(
        fonds: Fonds, query: Query, nature: Nature = None, date_from: DateFrom = None, date_to: DateTo = None,
        court: Annotated[str | None, Field(description="Juridiction exacte (CASS, JADE ; sans objet pour CONSTIT),"
                                                       " valeurs : `list_decision_filters`.")] = None,
        formation: Annotated[str | None, Field(description="Formation exacte (CASS, JADE ; sans objet pour"
                                                           " CONSTIT) ; valeurs : `list_decision_filters`.")] = None,
        sort: Sort = "relevance", limit: Limit = 20, offset: Offset = 0,
    ) -> Envelope[list[DecisionHit]]:
        """Recherche plein texte dans les décisions (titre et texte), les plus pertinentes d'abord
        (ou par date de la décision, `sort`). L'extrait encadre les termes trouvés par `**`."""
        store = store_of(fonds)
        return _envelope(store, [asdict(h) for h in call(
            store, store.search, query, nature, limit, offset, sort=sort, date_from=date_from, date_to=date_to,
            court=court, formation=formation)])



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
