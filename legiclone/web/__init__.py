"""Web pages: server-side rendering with Jinja2 over the core (ADR 0003).

No CDN, no remote font, no JavaScript: the CSS and the Marianne fonts ship with the package (`static/`) and every page is
served with a `Content-Security-Policy` restricted to the site itself. Every page quotes the DILA
source and the corpus date (footer), and every result its DILA identifier, state and validity dates.
"""

from pathlib import Path
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from markupsafe import Markup, escape
from starlette.templating import Jinja2Templates

from legiclone.store.legi import SearchUnavailable

HERE = Path(__file__).parent
PAGE_SIZE = 20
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
         "search_available": store.search_available if store else False, **context},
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
        store = _legi(request)
        codes = store.codes() if store else []
        return render(request, "home.html", store=store, page_fonds=False,
                      codes_in_force=[c for c in codes if c.state == "VIGUEUR"],
                      other_codes=[c for c in codes if c.state != "VIGUEUR"])

    # URLs before the fonds prefix (ADR 0008): LEGI pages.
    @r.get("/textes/{rest:path}")
    @r.get("/articles/{rest:path}")
    def legacy(request: Request, rest: str):
        url = "/legi" + request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(url, status_code=301)

    @r.get("/recherche")
    def search(request: Request, q: str = "", type: str = "articles", date: str = "", page: int = 1):
        store = _legi(request)
        at = date or None
        type = "textes" if type == "textes" else "articles"
        page = max(1, page)
        hits, error = [], None
        if q.strip():
            find = store.search_texts if type == "textes" else store.search_articles
            try:
                hits = find(q, at=at, limit=PAGE_SIZE + 1, offset=(page - 1) * PAGE_SIZE)
            except SearchUnavailable as e:
                return render_error(request, 503, f"Recherche indisponible : {e}")
            except ValueError as e:
                error = str(e)
        return render(request, "search.html", store=store, q=q, type=type, at=at, page=page, error=error,
                      hits=hits[:PAGE_SIZE], has_next=len(hits) > PAGE_SIZE)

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
            ids = list(_article_ids(tree))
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

    return r


def _article_ids(nodes):
    for node in nodes:
        if node.entry.kind == "article":
            yield node.entry.id
        else:
            yield from _article_ids(node.children)


def _article_page(request, article, at):
    store = _legi(request)
    history = store.article_history(article.cid, article.num) if article.num else []
    # Place of the article in the tree: at the requested date, or else at a date when this version is in force.
    section_at = at or (article.valid_from if article.valid_until else None)
    section = store.section(article.section_id, section_at) if article.section_id else None
    return render(request, "article.html", article=article, at=at, history=history,
                  links=store.links(article.id), section=section, section_at=section_at)
