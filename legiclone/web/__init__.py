"""Web pages: server-side rendering with Jinja2 over the core (ADR 0003).

No CDN, no remote font, no JavaScript: the CSS and the Marianne fonts ship with the package (`static/`) and every page is
served with a `Content-Security-Policy` restricted to the site itself. Every page quotes the DILA
source and the corpus date (footer), and every result its DILA identifier: with its state and validity dates
for a versioned text (LEGI), with its decision date for a decision (CONSTIT, CASS, JADE).
"""

import re
from pathlib import Path
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from markupsafe import Markup, escape
from starlette.templating import Jinja2Templates

from legiclone.store.jorf import tree_article_ids
from legiclone.store.legi import SearchUnavailable

HERE = Path(__file__).parent
PAGE_SIZE = 20
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
MAX_SECTION_ARTICLES = 500  # beyond this, a section page shows its tree instead of the articles' text
CSP = "default-src 'none'; style-src 'self'; img-src 'self'; font-src 'self'; form-action 'self'; base-uri 'none'"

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


def _state(state):
    return STATES.get(state, state) if state else "État inconnu"


def _excerpt(text):
    """Search excerpt with matched terms between `**` → escaped HTML with `<mark>`."""
    parts = escape(text).split("**")
    return Markup("".join(f"<mark>{p}</mark>" if i % 2 else p for i, p in enumerate(parts)))


def _qs(**params):
    """Query string without empty parameters, `?` included (or "")."""
    params = {k: v for k, v in params.items() if v not in (None, "")}
    return "?" + urlencode(params) if params else ""


templates = Jinja2Templates(directory=HERE / "templates")
templates.env.filters.update(state=_state, excerpt=_excerpt, path=lambda s: quote(s, safe=""))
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
         "base": f"/{store.corpus.key}" if store else "",
         "search_available": store.search_available if store else False,
         "titled": getattr(store, "titled", False),
         "nature_label": getattr(store, "nature_label", "Nature"),
         "case_label": getattr(store, "case_label", "pourvoi"),
         "search_choices": _search_choices(request), **context},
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
        return render(request, "home.html", store=store, page_fonds=False, legi=store,
                      decision_stores=_decision_stores(request), jorf=_jorf(request),
                      unsearchable=[s.corpus.fonds for s in library.stores() if not s.search_available],
                      codes_in_force=[c for c in codes if c.state == "VIGUEUR"],
                      other_codes=[c for c in codes if c.state != "VIGUEUR"])

    # URLs before the fonds prefix (ADR 0008): LEGI pages.
    @r.get("/textes/{rest:path}")
    @r.get("/articles/{rest:path}")
    def legacy(request: Request, rest: str):
        url = "/legi" + request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(url, status_code=301)

    @r.get("/recherche")
    def search(request: Request, q: str = "", type: str = "", date: str = "", page: int = 1):
        library = request.app.state.library
        choices = _search_choices(request)
        if type not in {value for value, _ in choices}:
            type = choices[0][0]
        jorf = type in ("jorf-textes", "jorf-articles")
        decisions = type not in ("articles", "textes") and not jorf
        store = library.get(type) if decisions else _jorf(request) if jorf else _legi(request)
        at = None if decisions or jorf else date or None
        page = max(1, page)
        hits, error = [], None
        if q.strip():
            offset = (page - 1) * PAGE_SIZE
            try:
                if decisions:
                    hits = store.search(q, limit=PAGE_SIZE + 1, offset=offset)
                elif jorf:
                    find = store.search_texts if type == "jorf-textes" else store.search_articles
                    hits = find(q, limit=PAGE_SIZE + 1, offset=offset)
                else:
                    find = store.search_texts if type == "textes" else store.search_articles
                    hits = find(q, at=at, limit=PAGE_SIZE + 1, offset=offset)
            except SearchUnavailable as e:
                return render_error(request, 503, f"Recherche indisponible : {e}")
            except ValueError as e:
                error = str(e)
        return render(request, "search.html", store=store, q=q, type=type, at=at, page=page, error=error,
                      decisions=decisions, jorf=jorf, hits=hits[:PAGE_SIZE], has_next=len(hits) > PAGE_SIZE)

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
    def jorf_home(request: Request, nor: str = "", num: str = "", nature: str = "", date: str = "", page: int = 1):
        store = _jorf(request)
        if store is None:
            return render_error(request, 404, "Page introuvable.")
        page = max(1, page)
        criteria = {"nor": nor.strip(), "num": num.strip(), "nature": nature, "date": date}
        if date and not _DATE_RE.fullmatch(date):
            return render_error(request, 422, f"Date invalide : {date!r} (format attendu AAAA-MM-JJ).")
        hits = store.find_texts(**{k: v or None for k, v in criteria.items()},
                                limit=PAGE_SIZE + 1, offset=(page - 1) * PAGE_SIZE)
        if (nor.strip() or num.strip()) and len(hits) == 1:
            return RedirectResponse(f"/jorf/textes/{quote(hits[0].id, safe='')}", status_code=302)
        return render(request, "jorf_home.html", hits=hits[:PAGE_SIZE], has_next=len(hits) > PAGE_SIZE, page=page,
                      criteria=criteria, searched=any(criteria.values()), natures=store.natures(),
                      journals=[] if any(criteria.values()) else store.journals(limit=5))

    @r.get("/jorf/jo")
    def journals(request: Request, date: str = "", page: int = 1):
        store = _jorf(request)
        if store is None:
            return render_error(request, 404, "Page introuvable.")
        if date and not _DATE_RE.fullmatch(date):
            return render_error(request, 422, f"Date invalide : {date!r} (format attendu AAAA-MM-JJ).")
        page = max(1, page)
        found = store.journals(date or None, PAGE_SIZE + 1, (page - 1) * PAGE_SIZE)
        return render(request, "journals.html", journals=found[:PAGE_SIZE], has_next=len(found) > PAGE_SIZE,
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
                      links=[] if current else [(l, _object_href(library, l.other_id)) for l in store.links(text_id)])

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
    def decisions(request: Request, fonds: str, numero: str = "", nature: str = "", page: int = 1):
        store = _decision_store(request, fonds)
        if store is None:
            return render_error(request, 404, "Page introuvable.")
        page = max(1, page)
        hits, has_next = [], False
        if numero.strip():
            hits = store.decisions_by_number(numero, nature or None)
            if len(hits) == 1:
                return RedirectResponse(f"/{store.corpus.key}/decisions/{quote(hits[0].id, safe='')}", status_code=302)
        else:
            hits = store.recent(nature or None, PAGE_SIZE + 1, (page - 1) * PAGE_SIZE)
            hits, has_next = hits[:PAGE_SIZE], len(hits) > PAGE_SIZE
        return render(request, "decisions.html", store=store, hits=hits, has_next=has_next, page=page,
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


_JORF_PATHS = {"JORFTEXT": "textes", "JORFARTI": "articles", "JORFCONT": "jo"}


def _object_href(library, object_id):
    """URL of a DILA object in a fonds loaded (JORF, LEGI), or None: never a link to a missing page."""
    if not object_id:
        return None
    jorf, legi = library.get("jorf"), library.get("legi")
    if object_id[:8] in _JORF_PATHS and jorf is not None and jorf.document(object_id):
        return f"/jorf/{_JORF_PATHS[object_id[:8]]}/{quote(object_id, safe='')}"
    if object_id.startswith("LEGIARTI") and legi is not None and legi.article(object_id):
        return f"/legi/articles/{quote(object_id, safe='')}"
    if object_id.startswith("LEGITEXT") and legi is not None and (t := legi.text_version(object_id)):
        return f"/legi/textes/{quote(t.cid, safe='')}"
    return None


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


def _search_choices(request):
    """(value of the `type` parameter, label) of each place the common search can look into."""
    choices = [("articles", "dans les articles (LEGI)"), ("textes", "dans les titres des textes (LEGI)")] \
        if _legi(request) else []
    if _jorf(request):
        choices += [("jorf-textes", "dans les titres et notices des textes du JO (JORF)"),
                    ("jorf-articles", "dans les articles du JO (JORF)")]
    return choices + [(s.corpus.key, f"dans les décisions ({s.corpus.fonds})") for s in _decision_stores(request)]


def _article_page(request, article, at):
    store = _legi(request)
    history = store.article_history(article.cid, article.num) if article.num else []
    # Place of the article in the tree: at the requested date, or else at a date when this version is in force.
    section_at = at or (article.valid_from if article.valid_until else None)
    section = store.section(article.section_id, section_at) if article.section_id else None
    return render(request, "article.html", article=article, at=at, history=history,
                  links=store.links(article.id), section=section, section_at=section_at)
