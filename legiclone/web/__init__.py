"""Web pages: server-side rendering with Jinja2 over the core (ADR 0003).

No CDN, no remote font: the CSS, the Marianne fonts and a small script (`app.js`, progressive enhancement, ADR 0010)
ship with the package (`static/`) and every page is served with a `Content-Security-Policy` restricted to the site
itself. Every page works without JavaScript. Every page quotes the DILA
source and the corpus date (footer), and every result its DILA identifier: with its state and validity dates
for a versioned text (LEGI), with its decision date for a decision (CONSTIT, CASS, JADE).
"""

import re
from dataclasses import dataclass, fields, replace
from pathlib import Path
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from markupsafe import Markup, escape
from starlette.templating import Jinja2Templates

from legiclone.resolve import object_href, resolve
from legiclone.store.jorf import tree_article_ids
from legiclone.store.legi import SEARCH_COUNT_CAP, SearchUnavailable

HERE = Path(__file__).parent
PAGE_SIZE = 20
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
MAX_SECTION_ARTICLES = 500  # beyond this, a section page shows its tree instead of the articles' text
CSP = ("default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'self'; img-src 'self'; font-src 'self';"
       " form-action 'self'; base-uri 'none'")
SYNTHESIS_SIZE = 3  # results of each source in the « Tout » view of the search

# Readable name of each fonds, on the home page.
FONDS_NAMES = {
    "legi": "Codes et lois (LEGI)",
    "jorf": "Journal officiel (JORF)",
    "cass": "Cour de cassation (CASS)",
    "jade": "Conseil d'État et juridictions administratives (JADE)",
    "constit": "Conseil constitutionnel (CONSTIT)",
}

# Codes listed on the home page by default (when in force in the corpus), found by title.
USUAL_CODES = (
    "Code civil", "Code pénal", "Code de procédure civile", "Code de procédure pénale", "Code du travail",
    "Code de commerce", "Code général des collectivités territoriales", "Code général des impôts",
    "Code de la sécurité sociale", "Code de la santé publique", "Code de la consommation", "Code de l'urbanisme",
    "Code de l'environnement", "Code de justice administrative",
)

STATES = {
    "VIGUEUR": "En vigueur",
    "VIGUEUR_DIFF": "En vigueur différée",
    "MODIFIE": "Modifié",
    "MODIFIE_MORT_NE": "Modifié (mort-né)",
    "ABROGE": "Abrogé",
    "ABROGE_DIFF": "Abrogé (différé)",
    "ANNULE": "Annulé",
    "PERIME": "Périmé",
    "TRANSFERE": "Transféré",
    "DISJOINT": "Disjoint",
    "SUBSTITUE": "Substitué",
}


# Readable names of the DILA natures (texts and decisions) and of the CASS formations, in the search filters.
NATURE_LABELS = {
    "CODE": "Code", "CONSTITUTION": "Constitution", "LOI": "Loi", "LOI_ORGANIQUE": "Loi organique",
    "LOI_CONSTIT": "Loi constitutionnelle", "ORDONNANCE": "Ordonnance", "DECRET": "Décret", "DECRET_LOI": "Décret-loi",
    "ARRETE": "Arrêté", "CIRCULAIRE": "Circulaire", "DELIBERATION": "Délibération", "DECISION": "Décision",
    "AVIS": "Avis", "INSTRUCTION": "Instruction", "RAPPORT": "Rapport", "ACCORD_FONCTION_PUBLIQUE": "Accord",
    "CONVENTION": "Convention", "TRAITE": "Traité", "ARRET": "Arrêt", "DECLARATION": "Déclaration",
    "ACCORD": "Accord", "LISTE": "Liste", "ANNONCE": "Annonce", "INFORMATIONS": "Informations",
}

# Choices of the search filters (ADR 0012): value in the URL → (value for the stores, label).
VALIDITY_CHOICES = {"": ("in_force", "En vigueur"), "abroge": ("repealed", "Plus en vigueur (abrogés, périmés…)"),
                    "toutes": ("all", "Toutes les versions")}
SORT_CHOICES = {"": ("relevance", "Pertinence"), "recent": ("date_desc", "Plus récents d'abord"),
                "ancien": ("date_asc", "Plus anciens d'abord")}


def _label(value):
    """Readable name of a DILA code (nature, formation…): `NATURE_LABELS`, else `CHAMBRE_SOCIALE` → « Chambre sociale »."""
    if value in NATURE_LABELS:
        return NATURE_LABELS[value]
    if value.isupper() and len(value) > 4:
        return value.replace("_", " ").capitalize()
    return value


def _state(state):
    return STATES.get(state, state) if state else "État inconnu"


def _excerpt(text):
    """Search excerpt with matched terms between `**` → escaped HTML with `<mark>`."""
    parts = escape(text).split("**")
    return Markup("".join(f"<mark>{p}</mark>" if i % 2 else p for i, p in enumerate(parts)))


def _fr_dates(text):
    """ISO dates (AAAA-MM-JJ) in `text` → JJ/MM/AAAA, for display."""
    return ISO_DATE.sub(r"\3/\2/\1", str(text)) if text is not None else text


def _number(n):
    """`n` with thin spaces between thousands (« 12 345 »)."""
    return f"{n:,}".replace(",", "\u202f")


def _count(n):
    """A capped search count (`search_count`): « 1 000+ » beyond the cap."""
    return f"{_number(SEARCH_COUNT_CAP)}+" if n > SEARCH_COUNT_CAP else _number(n)


def _qs(**params):
    """Query string without empty parameters, `?` included (or "")."""
    params = {k: v for k, v in params.items() if v not in (None, "")}
    return "?" + urlencode(params) if params else ""


templates = Jinja2Templates(directory=HERE / "templates")
templates.env.filters.update(state=_state, excerpt=_excerpt, path=lambda s: quote(s, safe=""), number=_number,
                             count=_count, fr_dates=_fr_dates, label=_label)
templates.env.globals.update(qs=_qs)


def _legi(request):
    return request.app.state.library.get("legi")


def render(request, name, status=200, store=None, page_fonds=None, **context):
    """Render template `name`. `store` is the fonds the page is about (default: from the URL, `/<fonds>/…`).

    The footer quotes the source of that fonds when `page_fonds` (default: a fonds is known), else every source.
    """
    library = request.app.state.library
    if store is None:
        store = library.get(request.url.path.split("/")[1])
    if page_fonds is None:
        page_fonds = store is not None
    context.setdefault("at", None)
    response = templates.TemplateResponse(
        request, name,
        {"corpora": library.corpora(), "corpus": store.corpus if store else None, "page_fonds": page_fonds,
         "store": store, "legi_loaded": library.get("legi") is not None,
         "base": f"/{store.corpus.key}" if store else "",
         "search_available": store.search_available if store else False,
         "titled": getattr(store, "titled", False),
         "nature_label": getattr(store, "nature_label", "Nature"),
         "case_label": getattr(store, "case_label", "pourvoi"), **context},
        status_code=status,
    )
    response.headers["Content-Security-Policy"] = CSP
    return response


def render_error(request, status, message):
    return render(request, "error.html", status, message=message)


def mount_web(app):
    """Add the web pages and their static files to the FastAPI `app` (whose `state.library` is set)."""
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    app.include_router(_router())


def _router():
    r = APIRouter(include_in_schema=False)

    @r.get("/")
    def home(request: Request):
        library = request.app.state.library
        store = _legi(request)
        codes = store.codes() if store else []
        in_force = {c.title: c for c in codes if c.state == "VIGUEUR" and c.title}
        return render(request, "home.html", store=store, page_fonds=False, body_class="home",
                      tiles=[_tile(s) for s in library.stores()], legi_search=store is not None,
                      fields=("vigueur", "date") if store is not None else (), filters=SearchFilters(),
                      usual_codes=[in_force[t] for t in USUAL_CODES if t in in_force], code_count=len(codes))

    # URLs before the fonds prefix (ADR 0008): LEGI pages.
    @r.get("/textes/{rest:path}")
    @r.get("/articles/{rest:path}")
    def legacy(request: Request, rest: str):
        url = "/legi" + request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(url, status_code=301)

    @r.get("/recherche")
    def search(request: Request, q: str = "", type: str = "tout", page: int = 1, fragment: bool = False,
               date: str = "", vigueur: str = "", nature: str = "", code: str = "", du: str = "", au: str = "",
               tri: str = "", juridiction: str = "", formation: str = ""):
        library = request.app.state.library
        if not fragment and (url := resolve(library, q)):
            return RedirectResponse(url, status_code=302)  # an identifier: the document itself (ADR 0010)
        sources = _search_sources(request)
        current = next((s for s in sources if s.type == type), None)
        if current is None:
            type = "tout"
        f = SearchFilters(date=date, vigueur=vigueur, nature=nature, code=code, du=du, au=au, tri=tri,
                          juridiction=juridiction, formation=formation)
        f = f.restricted(current.fields if current else ALL_FIELDS)
        at = f.date or None
        page = max(1, page)
        offset = (page - 1) * PAGE_SIZE

        def next_url(has_next):  # the fragment of the next results (infinite scroll)
            return "/recherche" + _qs(q=q, type=type, **f.params(), page=page + 1, fragment=1) if has_next else None

        if fragment:  # the next results of a tab, for the infinite scroll
            if current is None or not q.strip():
                return render_error(request, 404, "Page introuvable.")
            try:
                hits = current.search(q, f, PAGE_SIZE + 1, offset)
            except SearchUnavailable as e:
                return render_error(request, 503, f"Recherche indisponible : {e}")
            except ValueError as e:
                return render_error(request, 400, str(e))
            return _fragment(request, "search", hits[:PAGE_SIZE], next_url(len(hits) > PAGE_SIZE),
                             source=current, at=at)

        error, hits, has_next = None, [], False
        if q.strip():
            for s in sources:
                try:
                    s.count = s.counter(q, f.restricted(s.fields))
                except SearchUnavailable as e:
                    s.unavailable = str(e)
                except ValueError as e:
                    error = str(e)
                    break
        if not error and q.strip():
            if current is None:
                for s in sources:
                    if s.count:
                        s.hits = s.search(q, f.restricted(s.fields), SYNTHESIS_SIZE, 0)
            elif current.unavailable:
                return render_error(request, 503, f"Recherche indisponible : {current.unavailable}")
            else:
                hits = current.search(q, f, PAGE_SIZE + 1, offset)
                hits, has_next = hits[:PAGE_SIZE], len(hits) > PAGE_SIZE
        fields_shown = current.fields if current else (ALL_FIELDS if sources else ())
        return render(request, "search.html", store=current.store if current else None,
                      page_fonds=current is not None, body_class="search", kind="search", q=q, type=type, at=at,
                      page=page, error=error, sources=sources, source=current, hits=hits, has_next=has_next,
                      next_url=next_url(has_next), filters=f, fields=fields_shown,
                      choices=_filter_choices(request, current, f), summary=_filters_summary(request, current, f))

    @r.get("/legi/codes")
    def codes(request: Request):
        store = _legi(request)
        if store is None:
            return render_error(request, 404, "Page introuvable.")
        codes = store.codes()
        return render(request, "codes.html", codes_in_force=[c for c in codes if c.state == "VIGUEUR"],
                      other_codes=[c for c in codes if c.state != "VIGUEUR"])

    @r.get("/aide/mcp")
    async def help_mcp(request: Request):
        mcp = getattr(request.app.state, "mcp", None)
        tools = [(t.name, _first_sentence(t.description)) for t in await mcp.list_tools()] if mcp else []
        return render(request, "help_mcp.html", page_fonds=False, mcp_url=str(request.base_url) + "mcp",
                      tools=tools)

    @r.get("/legi/textes/{cid}")
    def text(request: Request, cid: str, date: str = "", section: str = ""):
        store = _legi(request)
        at = date or None
        version = store.text_at(cid, at)
        if version is None:
            return render_error(request, 404, f"Texte {cid} introuvable ou non en vigueur à cette date.")
        current = None
        if section:
            current = store.section(section, at)
            if current is None or current.cid != cid:
                return render_error(request, 404, f"Section {section} introuvable dans ce texte ou non en vigueur "
                                                  "à cette date.")
        if current is None:
            # First level, as on Légifrance: the whole tree of sections, then the text of first-level articles.
            tree = store.toc_tree(cid, None, at, articles=False)
            ids = [e.id for e in store.toc(cid, None, at) if e.kind == "article"]
        else:
            # Inside the tree: the text of every article of the section and of its sub-sections.
            tree = store.toc_tree(cid, section, at)
            ids = list(tree_article_ids(tree))
        too_big = len(ids) > MAX_SECTION_ARTICLES
        articles = {} if too_big else store.articles(ids)
        return render(request, "text.html", text=version, at=at, section=current, nodes=tree,
                      articles=articles, root_articles=[] if current else [articles[i] for i in ids if i in articles],
                      too_big=too_big, article_count=len(ids))

    @r.get("/legi/textes/{cid}/articles/{num}")
    def article_at(request: Request, cid: str, num: str, date: str = ""):
        at = date or None
        article = _legi(request).article_at(cid, num, at)
        if article is None:
            return render_error(request, 404, f"Article {num} du texte {cid} introuvable ou non en vigueur "
                                              "à cette date.")
        return _article_page(request, article, at)

    @r.get("/legi/articles/{article_id}")
    def article(request: Request, article_id: str):
        article = _legi(request).article(article_id)
        if article is None:
            return render_error(request, 404, f"Article {article_id} introuvable.")
        return _article_page(request, article, None)

    # Published texts (JORF): a publication date, neither state nor validity (ADR 0009).
    # Declared before `/{fonds}`, which would take `/jorf` for a fonds of decisions.

    @r.get("/jorf")
    def jorf_home(request: Request, nor: str = "", num: str = "", nature: str = "", date: str = "", page: int = 1,
                  fragment: bool = False):
        store = _jorf(request)
        if store is None:
            return render_error(request, 404, "Page introuvable.")
        page = max(1, page)
        criteria = {"nor": nor.strip(), "num": num.strip(), "nature": nature, "date": date}
        if date and not _DATE_RE.fullmatch(date):
            return render_error(request, 422, f"Date invalide : {date!r} (format attendu AAAA-MM-JJ).")
        hits = store.find_texts(**{k: v or None for k, v in criteria.items()},
                                limit=PAGE_SIZE + 1, offset=(page - 1) * PAGE_SIZE)
        has_next = len(hits) > PAGE_SIZE
        next_url = "/jorf" + _qs(**criteria, page=page + 1, fragment=1) if has_next else None
        if fragment:
            return _fragment(request, "jorf-texts", hits[:PAGE_SIZE], next_url)
        if (nor.strip() or num.strip()) and len(hits) == 1:
            return RedirectResponse(f"/jorf/textes/{quote(hits[0].id, safe='')}", status_code=302)
        return render(request, "jorf_home.html", kind="jorf-texts", hits=hits[:PAGE_SIZE], has_next=has_next,
                      next_url=next_url, page=page,
                      criteria=criteria, searched=any(criteria.values()), natures=store.natures(),
                      journals=[] if any(criteria.values()) else store.journals(limit=5))

    @r.get("/jorf/jo")
    def journals(request: Request, date: str = "", page: int = 1, fragment: bool = False):
        store = _jorf(request)
        if store is None:
            return render_error(request, 404, "Page introuvable.")
        if date and not _DATE_RE.fullmatch(date):
            return render_error(request, 422, f"Date invalide : {date!r} (format attendu AAAA-MM-JJ).")
        page = max(1, page)
        found = store.journals(date or None, PAGE_SIZE + 1, (page - 1) * PAGE_SIZE)
        has_next = len(found) > PAGE_SIZE
        next_url = "/jorf/jo" + _qs(date=date, page=page + 1, fragment=1) if has_next else None
        if fragment:
            return _fragment(request, "journals", found[:PAGE_SIZE], next_url)
        return render(request, "journals.html", kind="journals", hits=found[:PAGE_SIZE], has_next=has_next,
                      next_url=next_url,
                      page=page, date=date)

    @r.get("/jorf/jo/{journal_id}")
    def journal(request: Request, journal_id: str):
        store = _jorf(request)
        j = store.journal(journal_id) if store else None
        if j is None:
            return render_error(request, 404, f"Journal officiel {journal_id} introuvable.")
        return render(request, "journal.html", journal=j, nodes=_journal_tree(j.entries))

    @r.get("/jorf/textes/{text_id}")
    def jorf_text(request: Request, text_id: str, section: str = ""):
        store = _jorf(request)
        text = store.text(text_id) if store else None
        if text is None:
            return render_error(request, 404, f"Texte {text_id} introuvable.")
        current = None
        if section:
            current = store.section(section)
            if current is None or current.cid != text_id:
                return render_error(request, 404, f"Section {section} introuvable dans ce texte.")
        tree = store.toc_tree(text_id, section or None)
        ids = store.article_ids(text_id, section or None)
        too_big = len(ids) > MAX_SECTION_ARTICLES
        articles = {} if too_big else store.articles(ids)
        in_tree = set(tree_article_ids(tree))
        library = request.app.state.library
        return render(request, "jorf_text.html", text=text, section=current, nodes=tree, articles=articles,
                      orphans=[articles[i] for i in ids if i not in in_tree and i in articles],
                      too_big=too_big, article_count=len(ids),
                      links=[] if current else [(l, object_href(library, l.other_id)) for l in store.links(text_id)])

    @r.get("/jorf/articles/{article_id}")
    def jorf_article(request: Request, article_id: str):
        store = _jorf(request)
        a = store.article(article_id) if store else None
        if a is None:
            return render_error(request, 404, f"Article {article_id} introuvable.")
        return render(request, "jorf_article.html", a=a,
                      section=store.section(a.section_id) if a.section_id else None)

    # Fonds of decisions (CONSTIT…): no state, no validity, a decision date (ADR 0005).

    @r.get("/{fonds}")
    def fonds_home(request: Request, fonds: str):
        if _decision_store(request, fonds) is None:
            return render_error(request, 404, "Page introuvable.")
        return RedirectResponse(f"/{fonds.lower()}/decisions", status_code=302)

    @r.get("/{fonds}/decisions")
    def decisions(request: Request, fonds: str, numero: str = "", nature: str = "", page: int = 1,
                  fragment: bool = False):
        store = _decision_store(request, fonds)
        if store is None:
            return render_error(request, 404, "Page introuvable.")
        page = max(1, page)
        hits, has_next, next_url = [], False, None
        if numero.strip() and not fragment:
            hits = store.decisions_by_number(numero, nature or None)
            if len(hits) == 1:
                return RedirectResponse(f"/{store.corpus.key}/decisions/{quote(hits[0].id, safe='')}", status_code=302)
        else:
            hits = store.recent(nature or None, PAGE_SIZE + 1, (page - 1) * PAGE_SIZE)
            hits, has_next = hits[:PAGE_SIZE], len(hits) > PAGE_SIZE
            if has_next:
                next_url = f"/{store.corpus.key}/decisions" + _qs(nature=nature, page=page + 1, fragment=1)
            if fragment:
                return _fragment(request, "decisions", hits, next_url, store=store)
        return render(request, "decisions.html", store=store, kind="decisions", hits=hits, has_next=has_next,
                      next_url=next_url,
                      page=page,
                      number=numero.strip() or None, nature=nature or None, natures=store.natures(), error=None,
                      number_hint=store.number_hint)

    @r.get("/{fonds}/decisions/{decision_id}")
    def decision(request: Request, fonds: str, decision_id: str):
        store = _decision_store(request, fonds)
        d = store.decision(decision_id) if store else None
        if d is None:
            return render_error(request, 404, f"Décision {decision_id} introuvable.")
        return render(request, "decision.html", store=store, d=d)

    return r


def _jorf(request):
    return request.app.state.library.get("jorf")


def _journal_tree(entries):
    """Entries of a Journal officiel as nested `{"entry", "children"}`, following `parent_position`."""
    nodes, roots = {}, []
    for e in entries:
        node = nodes[e.position] = {"entry": e, "children": []}
        parent = nodes.get(e.parent_position)
        (parent["children"] if parent else roots).append(node)
    return roots


def _decision_stores(request):
    return [s for s in request.app.state.library.stores() if s.kind == "decisions"]


def _decision_store(request, key):
    store = request.app.state.library.get(key)
    return store if store is not None and store.kind == "decisions" else None


@dataclass(frozen=True)
class SearchFilters:
    """Filters and sort of the search page (ADR 0012), as named in its URL (French, like `date`); "" = default."""

    date: str = ""  # reference date of `vigueur` (empty: today)
    vigueur: str = ""  # `VALIDITY_CHOICES`
    nature: str = ""
    code: str = ""  # LEGITEXT… of a text, for the LEGI articles
    du: str = ""  # period: date of the text, of publication or of the decision
    au: str = ""
    tri: str = ""  # `SORT_CHOICES`
    juridiction: str = ""
    formation: str = ""

    def __post_init__(self):
        for name in fields(self):  # unknown choices fall back on the default
            object.__setattr__(self, name.name, (getattr(self, name.name) or "").strip())
        if self.vigueur not in VALIDITY_CHOICES:
            object.__setattr__(self, "vigueur", "")
        if self.tri not in SORT_CHOICES:
            object.__setattr__(self, "tri", "")

    @property
    def validity(self):
        return VALIDITY_CHOICES[self.vigueur][0]

    @property
    def sort(self):
        return SORT_CHOICES[self.tri][0]

    def restricted(self, names):
        """These filters, with only the `names` ones kept (the others back to their default)."""
        return replace(self, **{f.name: "" for f in fields(self) if f.name not in names})

    def params(self):
        """{URL parameter: value} of the filters set, for the links of the search page."""
        return {f.name: getattr(self, f.name) for f in fields(self) if getattr(self, f.name)}

    def common_params(self):
        """`params` of the filters every tab shares (`ALL_FIELDS`), for the links from one tab to another."""
        return self.restricted(ALL_FIELDS).params()

    def __bool__(self):
        return bool(self.params())

    def get(self, name):  # a value or None, for the stores
        return getattr(self, name) or None


ALL_FIELDS = ("vigueur", "date", "du", "au")  # filters of the « Tout » view, applied to each source they concern
_LEGI_FIELDS = ("vigueur", "date", "nature", "du", "au", "tri")


class _SearchSource:
    """A place the common search looks into: a `type` of the search page (a tab), its store and functions."""

    def __init__(self, type, label, title, store, search, counter, fields, natures=None):
        # `label`: short tab name (name of the base) ; `title`: full name, shown on hover and as a heading.
        self.type, self.label, self.title, self.store, self.fields = type, label, title, store, fields
        self.search, self.counter = search, counter  # (q, filters, limit, offset) -> hits ; (q, filters) -> count
        self.natures = natures  # () -> natures of the `nature` filter
        self.count, self.unavailable, self.hits = None, None, []  # set by the search page

    @property
    def dated(self):  # versions in force at a date (LEGI)
        return "date" in self.fields


def _search_sources(request):
    """The places the common search looks into, in the order of the tabs: LEGI, JORF, then each fonds of decisions."""
    sources = []
    if legi := _legi(request):
        def legi_articles(f):
            return {"cid": f.get("code"), **legi_texts(f)}

        def legi_texts(f):
            return {"nature": f.get("nature"), "at": f.get("date"), "validity": f.validity,
                    "date_from": f.get("du"), "date_to": f.get("au")}

        sources += [
            _SearchSource("articles", "LEGI · articles", "Articles des codes et lois (LEGI)", legi,
                          lambda q, f, limit, offset: legi.search_articles(
                              q, limit=limit, offset=offset, sort=f.sort, **legi_articles(f)),
                          lambda q, f: legi.search_articles_count(q, **legi_articles(f)),
                          (*_LEGI_FIELDS, "code"), legi.natures),
            _SearchSource("textes", "LEGI · textes", "Titres des codes et lois (LEGI)", legi,
                          lambda q, f, limit, offset: legi.search_texts(
                              q, limit=limit, offset=offset, sort=f.sort, **legi_texts(f)),
                          lambda q, f: legi.search_texts_count(q, **legi_texts(f)), _LEGI_FIELDS, legi.natures),
        ]
    if jorf := _jorf(request):
        def jorf_filters(f):
            return {"nature": f.get("nature"), "date_from": f.get("du"), "date_to": f.get("au")}

        jorf_fields = ("nature", "du", "au", "tri")
        sources += [
            _SearchSource("jorf-textes", "JORF · textes", "Titres et notices des textes du Journal officiel (JORF)", jorf,
                          lambda q, f, limit, offset: jorf.search_texts(
                              q, limit=limit, offset=offset, sort=f.sort, **jorf_filters(f)),
                          lambda q, f: jorf.search_texts_count(q, **jorf_filters(f)), jorf_fields, jorf.natures),
            _SearchSource("jorf-articles", "JORF · articles", "Articles du Journal officiel (JORF)", jorf,
                          lambda q, f, limit, offset: jorf.search_articles(
                              q, limit=limit, offset=offset, sort=f.sort, **jorf_filters(f)),
                          lambda q, f: jorf.search_articles_count(q, **jorf_filters(f)), jorf_fields, jorf.natures),
        ]
    for store in _decision_stores(request):
        def decision_filters(f, store=store):
            filters = {"nature": f.get("nature"), "date_from": f.get("du"), "date_to": f.get("au")}
            if store.court_column:
                filters["court"] = f.get("juridiction")
            if store.formation_column:
                filters["formation"] = f.get("formation")
            return filters

        fields_ = ("nature", "du", "au", "tri")
        fields_ += ("juridiction",) * bool(store.court_column) + ("formation",) * bool(store.formation_column)
        sources.append(_SearchSource(
            store.corpus.key, store.corpus.fonds,
            FONDS_NAMES.get(store.corpus.key, f"Décisions ({store.corpus.fonds})"), store,
            lambda q, f, limit, offset, store=store, filters=decision_filters: store.search(
                q, limit=limit, offset=offset, sort=f.sort, **filters(f)),
            lambda q, f, store=store, filters=decision_filters: store.search_count(q, **filters(f)),
            fields_, store.natures))
    return sources


def _filter_choices(request, source, f):
    """Options of the `<select>` filters of `source` (None: the « Tout » view): {name: [(value, label)]}."""
    choices = {"vigueur": [(k, label) for k, (_, label) in VALIDITY_CHOICES.items()],
               "tri": [(k, label) for k, (_, label) in SORT_CHOICES.items()]}
    if source is None:
        return choices
    if source.natures:
        values = [n if isinstance(n, str) else n[0] for n in source.natures()]
        choices["nature"] = [(v, _label(v)) for v in values if v]
        choices["nature_label"] = getattr(source.store, "nature_label", "Nature du texte")
    if "code" in source.fields:
        codes = [(c.cid, c.title or c.cid) for c in source.store.codes() if c.state == "VIGUEUR"]
        if f.code and f.code not in {cid for cid, _ in codes}:  # e.g. a text that is not a code in force
            text = source.store.text_at(f.code) or source.store.text_version(f.code)
            codes.insert(0, (f.code, (text.title if text else None) or f.code))
        choices["code"] = codes
    if "juridiction" in source.fields or "formation" in source.fields:
        facets = source.store.facets()
        choices["juridiction"] = [(v, v) for v in facets["court"]]
        choices["formation"] = [(v, _label(v)) for v in facets["formation"]]
    return choices


def _filters_summary(request, source, f):
    """The filters in force, in words, for the line above the results: « versions en vigueur le …, lois »."""
    parts = []
    if (source.dated if source else _legi(request) is not None):
        when = f"le {_fr_dates(f.date)}" if f.date else "aujourd'hui"
        parts.append({"in_force": f"versions en vigueur {when}",
                      "repealed": f"textes et articles plus en vigueur {when}",
                      "all": "toutes les versions"}[f.validity])
    if f.nature:
        parts.append(f"nature : {_label(f.nature)}")
    if f.code and source is not None and "code" in source.fields:
        text = source.store.text_at(f.code) or source.store.text_version(f.code)
        parts.append(f"dans : {(text.title if text else None) or f.code}")
    if f.juridiction:
        parts.append(f"juridiction : {f.juridiction}")
    if f.formation:
        parts.append(f"formation : {_label(f.formation)}")
    if f.du or f.au:
        parts.append(("du " + _fr_dates(f.du) if f.du else "") + (" " if f.du and f.au else "")
                     + ("au " + _fr_dates(f.au) if f.au else ""))
    if f.tri:
        parts.append(SORT_CHOICES[f.tri][1].lower())
    return parts


def _tile(store):
    """What the home page shows of a fonds: name, link, number of documents."""
    key = store.corpus.key
    href = {"texts": "/legi/codes", "published": "/jorf"}.get(store.kind, f"/{key}/decisions")
    link = {"texts": "Tous les codes", "published": "Textes et numéros du JO"}.get(store.kind,
                                                                                 "Toutes les décisions")
    return {"store": store, "name": FONDS_NAMES.get(key, store.corpus.fonds), "href": href, "link": link}


def _fragment(request, kind, hits, next_url, **context):
    """The `<li>` of the next results of a list (infinite scroll, ADR 0010); the URL of the next ones in `X-Next`."""
    response = render(request, "_hits.html", kind=kind, hits=hits, **context)
    if next_url:
        response.headers["X-Next"] = next_url
    return response


def _first_sentence(text):
    """First paragraph of a tool description."""
    return (text or "").strip().split("\n\n")[0].replace("\n", " ")


def _article_page(request, article, at):
    store = _legi(request)
    history = store.article_history(article.cid, article.num) if article.num else []
    # Place of the article in the tree: at the requested date, or else at a date when this version is in force.
    section_at = at or (article.valid_from if article.valid_until else None)
    section = store.section(article.section_id, section_at) if article.section_id else None
    return render(request, "article.html", article=article, at=at, history=history,
                  links=store.links(article.id), section=section, section_at=section_at)
