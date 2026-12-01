import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import legiclone.web

CODE_CIVIL = "LEGITEXT000006070721"
ART_1240 = "LEGIARTI000032041571"
ART_1242_OLD = "LEGIARTI000006437058"
CHAPITRE_1ER = "LEGISCTA000032021488"
LOI_70_1208 = "JORFTEXT000000874448"
SOURCE = "DILA, fonds LEGI (open data Légifrance), corpus du 2026-11-16"
WEB_SOURCE = "DILA, fonds LEGI (open data Légifrance), corpus du 16/11/2026"  # dates JJ/MM/AAAA on web pages
REMOTE = re.compile(r"https?://|//[a-z0-9.-]+\.[a-z]{2,}/", re.IGNORECASE)


@pytest.fixture(scope="module")
def client(make_app):
    with TestClient(make_app()) as c:
        yield c


def page(client, url, status=200, **params):
    r = client.get(url, params=params)
    assert r.status_code == status, r.text
    assert r.headers["content-type"].startswith("text/html")
    assert "default-src 'none'" in r.headers["content-security-policy"]
    # Every page quotes the source and the corpus date, and loads nothing remote (its own address aside).
    assert WEB_SOURCE in r.text
    html = r.text.replace(str(client.base_url), "")
    assert not REMOTE.search(html), REMOTE.search(html)
    return r.text


def test_home_lists_codes(client):
    html = page(client, "/")
    assert 'action="/recherche"' in html and 'id="q"' in html and '<body class="home">' in html
    assert html.count('id="q"') == 1  # no search bar in the header of the home page
    assert '<details class="options">' in html and 'type="date" name="date"' in html and 'class="hint"' in html
    # The usual codes in force, to pin, and the link to all codes.
    assert (f'<li data-cid="{CODE_CIVIL}" data-title="Code civil"><a href="/legi/textes/{CODE_CIVIL}">Code civil</a>'
            in html)
    assert 'class="pin" aria-pressed="false"' in html and 'data-pinned-title="Mes codes épinglés"' in html
    assert 'href="/legi/codes">Tous les codes (' in html
    assert '<section id="history" hidden>' in html and "data-clear-history" in html
    assert "Fonds disponibles" not in html and "/legi/textes/LEGITEXT…" not in html


def test_codes_page(client):
    html = page(client, "/legi/codes")
    assert 'data-filter="#codes"' in html and 'id="codes"' in html and 'placeholder="Filtrer les codes"' in html
    assert f'<li data-cid="{CODE_CIVIL}" data-title="Code civil">' in html and 'class="pin"' in html


def test_codes_page_without_legi(make_full_app):
    with TestClient(make_full_app(legi=False)) as c:
        assert c.get("/legi/codes").status_code == 404


def test_section_breadcrumb(client):
    html = page(client, f"/legi/textes/{CODE_CIVIL}", date="2020-01-01", section=CHAPITRE_1ER)
    assert "La responsabilité extracontractuelle en général" in html
    for ancestor in ("LEGISCTA000006090271", "LEGISCTA000032040794", "LEGISCTA000032021486"):
        assert f"section={ancestor}" in html
    assert "Livre III</a>" in html and "Sous-titre II</a>" in html
    page(client, f"/legi/textes/{CODE_CIVIL}", 404, date="2010-01-01", section=CHAPITRE_1ER)


def test_article_breadcrumb(client):
    html = page(client, f"/legi/articles/{ART_1240}")
    assert f"section={CHAPITRE_1ER}" in html and "Chapitre Ier</a>" in html


def test_article_at_date(client):
    html = page(client, f"/legi/textes/{CODE_CIVIL}/articles/1240", date="2020-01-01")
    assert ART_1240 in html and "Tout fait quelconque de l&#39;homme" in html
    assert "En vigueur" in html and "du 01/10/2016" in html and " au " not in html.split("du 01/10/2016")[1][:10]
    assert "Code civil" in html and "LEGIARTI000006438819" in html  # link (concordance)


def test_article_history(client):
    html = page(client, f"/legi/articles/{ART_1242_OLD}")
    assert html.count('href="/legi/articles/LEGIARTI') >= 2  # the two other versions
    assert "LEGIARTI000051786000" in html


def test_text_root_shows_whole_tree(client):
    html = page(client, f"/legi/textes/{CODE_CIVIL}", date="2020-01-01")
    assert f"section={CHAPITRE_1ER}" in html  # four levels down
    assert "Tout fait quelconque" not in html  # no article text at the root of a code


def test_section_shows_articles_text(client):
    html = page(client, f"/legi/textes/{CODE_CIVIL}", date="2020-01-01", section="LEGISCTA000032021486")
    assert f'id="{CHAPITRE_1ER}"' in html and f'href="#{CHAPITRE_1ER}"' in html  # sub-section and local toc
    assert f'id="{ART_1240}"' in html and "Tout fait quelconque de l&#39;homme" in html
    assert f'/legi/textes/{CODE_CIVIL}/articles/1240?date=2020-01-01' in html


def test_big_section_shows_tree(client, monkeypatch):
    monkeypatch.setattr(legiclone.web, "MAX_SECTION_ARTICLES", 2)
    html = page(client, f"/legi/textes/{CODE_CIVIL}", date="2020-01-01", section=CHAPITRE_1ER)
    assert "trop volumineuse" in html and "Tout fait quelconque" not in html
    assert f'/legi/textes/{CODE_CIVIL}/articles/1240?date=2020-01-01' in html


def test_text_without_sections_shows_articles(client):
    html = page(client, f"/legi/textes/{LOI_70_1208}", date="2010-01-01")
    assert 'id="LEGIARTI000006272797"' in html


def test_search(client):
    html = page(client, "/recherche", q="dommage autrui", date="2020-01-01", type="articles")
    assert ART_1240 in html and "<mark>" in html
    html = page(client, "/recherche", q="civil", type="textes")
    assert f"/legi/textes/{CODE_CIVIL}" in html
    assert "Recherche vide" in page(client, "/recherche", q='""')


def test_search_all_view(client):
    """By default, the « Tout » view: the best results of each source, its count, a tab per source."""
    html = page(client, "/recherche", q="dommage autrui", date="2020-01-01")
    assert '<body class="search">' in html and html.count('id="q"') == 1
    assert 'class="synthesis"' in html and ART_1240 in html
    assert '<a href="/recherche?q=dommage+autrui&amp;date=2020-01-01" aria-current="page">Tout</a>' in html
    tab = re.search(r'<a href="/recherche\?q=dommage\+autrui&amp;type=articles&amp;date=2020-01-01"[^>]*>'
                    r'LEGI · articles <span class="count">(\d+)</span>', html)
    assert tab and int(tab.group(1)) >= 1
    assert re.search(r'type=textes&amp;date=2020-01-01" title="Titres des codes et lois \(LEGI\)" class="empty">LEGI · textes <span class="count">0', html)
    assert "Voir " in html and 'value="2020-01-01" form="search"' in html  # the date kept in the options
    assert html.count("<li>") <= 3  # at most 3 results by source


def test_tabs_short_names_full_title(client):
    html = page(client, "/recherche", q="loi")
    assert re.search(r'title="Articles des codes et lois \(LEGI\)"[^>]*>LEGI · articles', html)
    assert "<h2>Articles des codes et lois (LEGI)" in html  # full name as heading of the « Tout » view


def test_theme_toggle(client):
    html = page(client, "/")
    # theme.js before the style sheet (no flash of the other theme), the button revealed by app.js
    assert html.index('<script src="/static/theme.js"></script>') < html.index('href="/static/style.css"')
    assert 'data-theme-toggle hidden' in html
    js = client.get("/static/theme.js")
    assert js.status_code == 200 and "lc.theme" in js.text and "http" not in js.text
    assert "data-theme-toggle" in client.get("/static/app.js").text
    assert ":root[data-theme=dark]" in client.get("/static/style.css").text


def test_search_tab(client):
    html = page(client, "/recherche", q="loi", type="articles")
    assert 'type=articles" title="Articles des codes et lois (LEGI)" aria-current="page"' in html
    assert '<details class="options">' in html and 'name="vigueur"' in html  # closed: no filter set
    assert '<details class="options" open>' in page(client, "/recherche", q="loi", type="articles", vigueur="toutes")
    assert '<input type="hidden" name="type" value="articles">' in html


def hit_ids(html):
    return re.findall(r"(LEGIARTI\d+)", re.sub(r'<nav class="tabs".*?</nav>', "", html, flags=re.DOTALL))


def test_search_filters_articles(client):
    q = {"q": "responsabilite", "type": "articles"}
    default = hit_ids(page(client, "/recherche", **q))
    toutes = hit_ids(page(client, "/recherche", vigueur="toutes", **q))
    assert default and len(set(toutes)) > len(set(default))  # by default, only the versions in force
    html = page(client, "/recherche", code=CODE_CIVIL, vigueur="toutes", **q)
    assert set(hit_ids(html)) < set(toutes) and "dans : Code civil" in html
    assert not hit_ids(page(client, "/recherche", nature="LOI", vigueur="toutes", **q))
    assert set(hit_ids(page(client, "/recherche", nature="CODE", vigueur="toutes", **q))) < set(toutes)
    html = page(client, "/recherche", q="loi", type="articles", vigueur="abroge")
    assert set(hit_ids(html)) == {"LEGIARTI000006272797", "LEGIARTI000006645952"}
    assert "plus en vigueur aujourd" in html and '<option value="abroge" selected>' in html
    html = page(client, "/recherche", vigueur="toutes", tri="recent", **q)
    assert hit_ids(html)[0] == "LEGIARTI000051786000" and "plus récents" in html.lower()
    ids = hit_ids(page(client, "/recherche", vigueur="toutes", tri="ancien", **q))
    assert ids[0] == "LEGIARTI000006527528" and ids[-1] == "LEGIARTI000051786000"
    html = page(client, "/recherche", vigueur="toutes", du="1990-01-01", au="2016-10-01", **q)
    assert len(set(hit_ids(html))) == 3 and "du 01/01/1990 au 01/10/2016" in html
    assert 'value="1990-01-01"' in html and '<details class="options" open>' in html


def test_search_filters_texts_and_choices(client):
    html = page(client, "/recherche", q="loi", type="textes", vigueur="toutes", nature="LOI")
    assert "LEGITEXT000006068346" in html and "LEGITEXT000047817427" not in html and "nature : " in html
    assert '<option value="LOI" selected>' in html and '<option value="CODE">' in html
    html = page(client, "/recherche", q="loi", type="textes", vigueur="toutes", du="1990-01-01", au="2000-01-01")
    assert "LEGITEXT000005621204" in html and "LEGITEXT000006068346" not in html


def test_search_filters_tabs_and_all_view(client):
    html = page(client, "/recherche", q="loi", type="articles", vigueur="toutes", date="2020-01-01", du="1990-01-01",
                au="2000-01-01", nature="LOI", code=CODE_CIVIL, tri="recent")
    tabs = re.search(r'<nav class="tabs".*?</nav>', html, flags=re.DOTALL).group(0)
    assert "vigueur=toutes" in tabs and "date=2020-01-01" in tabs and "du=1990-01-01" in tabs and "au=2000-01-01" in tabs
    assert "nature=" not in tabs and "code=" not in tabs and "tri=" not in tabs  # only the filters every tab shares
    html = page(client, "/recherche", q="loi", du="1990-01-01", au="2000-01-01", vigueur="toutes")
    assert 'class="synthesis"' in html and "LEGIARTI000006417207" in html and "LEGIARTI000051786000" not in html
    assert "du 01/01/1990 au 01/01/2000" in html and "toutes les versions" in html
    assert 'value="1990-01-01"' in html


def test_search_invalid_date_is_a_message(client):
    for params in ({"du": "hier"}, {"au": "2026-02-31"}):
        for type in ("tout", "articles"):
            html = page(client, "/recherche", q="loi", type=type, **params)
            assert "invalide" in html and "AAAA-MM-JJ" in html and 'class="hits"' not in html
    r = client.get("/recherche", params={"q": "loi", "type": "articles", "du": "hier", "fragment": 1})
    assert r.status_code == 400


def test_search_in_text_form(client):
    html = page(client, f"/legi/textes/{CODE_CIVIL}", date="2020-01-01")
    assert 'action="/recherche"' in html and "Rechercher dans ce texte" in html
    assert f'<input type="hidden" name="code" value="{CODE_CIVIL}">' in html
    assert '<input type="hidden" name="type" value="articles">' in html
    assert '<input type="hidden" name="date" value="2020-01-01">' in html
    assert '<input type="hidden" name="date"' not in page(client, f"/legi/textes/{CODE_CIVIL}")
    # The form's target: articles of this text only, as of the date.
    html = page(client, "/recherche", q="dommage autrui", type="articles", code=CODE_CIVIL, date="2020-01-01",
                vigueur="")
    assert ART_1240 in html and "dans : Code civil" in html


def test_search_count_display():
    assert legiclone.web._count(1001) == "1\u202f000+"
    assert legiclone.web._count(1000) == "1\u202f000" and legiclone.web._count(7) == "7"


def test_search_identifier_redirects(client):
    for q, url in [(ART_1240, f"/legi/articles/{ART_1240}"), (f"  {ART_1240.lower()} ", f"/legi/articles/{ART_1240}"),
                   (CODE_CIVIL, f"/legi/textes/{CODE_CIVIL}")]:
        r = client.get("/recherche", params={"q": q}, follow_redirects=False)
        assert (r.status_code, r.headers["location"]) == (302, url)
    # An unknown identifier or a bare number is searched.
    assert client.get("/recherche", params={"q": "LEGIARTI000000000000"}, follow_redirects=False).status_code == 200
    assert client.get("/recherche", params={"q": "1240"}, follow_redirects=False).status_code == 200


def test_search_infinite_scroll(client, monkeypatch):
    monkeypatch.setattr(legiclone.web, "PAGE_SIZE", 3)
    html = page(client, "/recherche", q="loi", type="articles", vigueur="toutes")  # filters kept from page to page
    next_url = "/recherche?q=loi&amp;type=articles&amp;vigueur=toutes&amp;page=2&amp;fragment=1"
    assert f'<ol class="hits" start="1" data-next="{next_url}">' in html
    assert re.search(r'</ol>\s*<nav class="pages">', html)  # fallback without JS, next to the list
    r = client.get("/recherche", params={"q": "loi", "type": "articles", "vigueur": "toutes", "page": 2, "fragment": 1})
    assert r.status_code == 200 and r.headers["x-next"] == "/recherche?q=loi&type=articles&vigueur=toutes&page=3&fragment=1"
    assert r.text.strip().startswith("<li>") and "<html" not in r.text and "<footer" not in r.text
    assert r.text.count("<li>") == 3 and "LEGIARTI" in r.text
    r = client.get("/recherche", params={"q": "loi", "type": "articles", "vigueur": "toutes", "page": 3, "fragment": 1})
    assert r.text.count("<li>") == 2 and "x-next" not in r.headers


def test_lists_infinite_scroll(make_full_app):
    with TestClient(make_full_app(jade=True, jorf=True)) as c:
        html = c.get("/jade/decisions").text
        assert 'data-next="/jade/decisions?page=2&amp;fragment=1"' in html
        r = c.get("/jade/decisions", params={"page": 2, "fragment": 1})
        assert r.text.count("<li>") == 20 and r.headers["x-next"] == "/jade/decisions?page=3&fragment=1"
        assert "CETATEXT" in r.text and "<footer" not in r.text
        r = c.get("/jade/decisions", params={"page": 5, "fragment": 1})
        assert 0 < r.text.count("<li>") < 20 and "x-next" not in r.headers
        assert 'data-next="/jorf?page=2&amp;fragment=1"' in c.get("/jorf").text
        r = c.get("/jorf", params={"page": 2, "fragment": 1})
        assert r.text.strip().startswith("<li>") and "JORFTEXT" in r.text
        r = c.get("/jorf/jo", params={"fragment": 1})
        assert r.status_code == 200 and "JORFCONT" in r.text and "<footer" not in r.text


def test_html_is_escaped(client):
    html = page(client, "/recherche", q="<script>x</script>")
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_errors_are_html(client):
    assert "introuvable" in page(client, "/legi/articles/LEGIARTI000000000000", 404)
    assert "non en vigueur" in page(client, f"/legi/textes/{CODE_CIVIL}/articles/1240", 404, date="1700-01-01")
    assert "Date invalide" in page(client, f"/legi/textes/{CODE_CIVIL}", 422, date="2020-02-30")
    assert "introuvable" in page(client, "/nope", 404)
    # The API keeps its JSON errors.
    assert client.get("/api/legi/nope").json()["error"]


def test_home_lists_corpora(client):
    html = page(client, "/")
    assert '<h2><a href="/legi/codes">Codes et lois (LEGI)</a></h2>' in html
    assert "Corpus du 16/11/2026 · 10 textes" in html
    assert '<ul class="latest">' not in html


def test_document_pages_have_meta_and_copy(client):
    html = page(client, f"/legi/articles/{ART_1240}")
    assert f'<meta name="lc-doc" content="Article 1240 — Code civil" data-id="{ART_1240}">' in html
    assert f'<button type="button" class="copy" data-copy="{ART_1240}"' in html and ">Copier</button>" in html
    assert re.search(r'<nav class="crumbs"[^>]*><a href="/">Accueil</a>', html)
    html = page(client, f"/legi/textes/{CODE_CIVIL}")
    assert f'<meta name="lc-doc" content="Code civil" data-id="{CODE_CIVIL}">' in html
    assert 'id="q"' in html and 'class="quick"' in html  # the search bar in the header


def test_footer_links(client):
    html = page(client, "/")
    assert '<a href="/api/openapi.json">API REST</a>' in html
    assert '<a href="/aide/mcp">Utiliser avec une IA (MCP)</a>' in html


def test_help_mcp(client):
    html = page(client, "/aide/mcp")
    assert 'class="help"' in html and "http://testserver/mcp" in html
    assert "claude mcp add --transport http lexpresso http://testserver/mcp" in html
    assert '"mcpServers"' in html.replace("&#34;", '"') and "Streamable HTTP" in html
    for tool in ("corpus_info", "get_article_at", "search_articles"):
        assert f"<code>{tool}</code>" in html
    assert "Lecture seule" in html and "DNS rebinding" in html and "/api/openapi.json" in html


@pytest.mark.parametrize("old, new", [
    (f"/textes/{CODE_CIVIL}?date=2020-01-01", f"/legi/textes/{CODE_CIVIL}?date=2020-01-01"),
    (f"/textes/{CODE_CIVIL}/articles/1240", f"/legi/textes/{CODE_CIVIL}/articles/1240"),
    (f"/articles/{ART_1240}", f"/legi/articles/{ART_1240}"),
])
def test_old_urls_redirect(client, old, new):
    # URLs before the fonds prefix (ADR 0008) stay valid.
    r = client.get(old, follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (301, new)
    assert client.get(old).status_code == 200


def test_search_unavailable(make_app):
    with TestClient(make_app(fts=False)) as c:
        html = page(c, "/recherche", q="dommage")  # « Tout »: a warning, not an error
        assert 'class="badge badge-warn"' in html and "indisponible" in html
        assert "indisponible" in page(c, "/recherche", 503, q="dommage", type="articles")
        assert "badge-warn" in page(c, "/")


def test_static_css(client):
    r = client.get("/static/style.css")
    assert r.status_code == 200 and "text/css" in r.headers["content-type"]


def test_script_served_and_allowed(client):
    r = client.get("/static/app.js")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"]
    assert not REMOTE.search(r.text)
    html = client.get("/").text
    assert '<script src="/static/app.js" defer></script>' in html
    csp = client.get("/").headers["content-security-policy"]
    assert "script-src 'self'" in csp and "connect-src 'self'" in csp and "unsafe" not in csp


def test_marianne_fonts_served_locally(client):
    """Every font declared in the CSS is shipped in the package and served by the site."""
    css = client.get("/static/style.css").text
    fonts = re.findall(r"url\((fonts/[^)]+\.woff2)\)", css)
    assert fonts and "Marianne" in css
    for font in fonts:
        r = client.get(f"/static/{font}")
        assert r.status_code == 200 and r.content[:4] == b"wOF2", font
    assert "font-src 'self'" in client.get("/").headers["content-security-policy"]


def test_no_remote_resource_in_package():
    """No template or static file references a remote resource (ADR 0003)."""
    binary = {".pyc", ".woff2"}
    files = [f for f in Path(legiclone.web.__file__).parent.rglob("*") if f.is_file() and f.suffix not in binary]
    assert any(f.suffix == ".css" for f in files) and any(f.suffix == ".html" for f in files)
    for f in files:
        assert not REMOTE.search(f.read_text(encoding="utf-8")), f
