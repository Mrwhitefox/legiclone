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
REMOTE = re.compile(r"https?://|//[a-z0-9.-]+\.[a-z]{2,}/", re.I)


@pytest.fixture(scope="module")
def client(make_app):
    with TestClient(make_app()) as c:
        yield c


def page(client, url, status=200, **params):
    r = client.get(url, params=params)
    assert r.status_code == status, r.text
    assert r.headers["content-type"].startswith("text/html")
    assert "default-src 'none'" in r.headers["content-security-policy"]
    # Every page quotes the source and the corpus date, and loads nothing remote.
    assert SOURCE in r.text
    assert not REMOTE.search(r.text), REMOTE.search(r.text)
    return r.text


def test_home_lists_codes(client):
    html = page(client, "/")
    assert 'action="/recherche"' in html
    assert f'href="/legi/textes/{CODE_CIVIL}">Code civil</a>' in html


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
    assert "En vigueur" in html and "du 2016-10-01" in html and "sans date de fin" in html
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
    html = page(client, "/recherche", q="dommage autrui", date="2020-01-01")
    assert ART_1240 in html and "<mark>" in html
    html = page(client, "/recherche", q="civil", type="textes")
    assert f"/legi/textes/{CODE_CIVIL}" in html
    assert "Recherche vide" in page(client, "/recherche", q='""')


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
    assert "<strong>LEGI</strong> — corpus du 2026-11-16" in html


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
        assert "indisponible" in page(c, "/recherche", 503, q="dommage")


def test_static_css(client):
    r = client.get("/static/style.css")
    assert r.status_code == 200 and "text/css" in r.headers["content-type"]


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
