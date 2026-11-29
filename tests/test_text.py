from legiclone.text import fix_cp1252, fix_double_escaped_entities, html_to_text


def test_empty():
    assert html_to_text(None) == ""
    assert html_to_text("   ") == ""


def test_plain_text_unchanged():
    assert html_to_text("Tout fait quelconque de l'homme") == "Tout fait quelconque de l'homme"


def test_br_and_paragraphs_become_lines():
    assert html_to_text("<p>Alinéa 1</p><p>Alinéa 2<br/>suite</p>") == "Alinéa 1\nAlinéa 2\nsuite"


def test_entities_decoded_and_spaces_normalised():
    assert html_to_text("L&apos;article&nbsp;1240 &amp;  suivants\n  du code") == "L'article 1240 & suivants\ndu code"


def test_table_rows_and_cells():
    html = "<table><tr><td>Taux</td><td>5 %</td></tr><tr><td>Plafond</td><td>100 €</td></tr></table>"
    assert html_to_text(html) == "Taux | 5 %\nPlafond | 100 €"


def test_no_markup_left():
    out = html_to_text('<div class="x"><b>Gras</b> et <i>italique</i><!-- note --><font size="2">.</font></div>')
    assert out == "Gras et italique."
    assert "<" not in out


def test_fix_cp1252():
    assert fix_cp1252(None) is None
    assert fix_cp1252("") == ""
    assert fix_cp1252("attendu\x85 \x93c\x9cur\x94") == "attendu… “cœur”"
    assert fix_cp1252("\x81") == "\x81"  # undefined in cp1252: left as is
    assert fix_cp1252("L.761\x8f1") == "L.761-1"  # JADE: &#143; used as a hyphen
    assert fix_cp1252("Président : é ü") == "Président : é ü"


def test_fix_double_escaped_entities():
    assert fix_double_escaped_entities(None) is None
    assert fix_double_escaped_entities("") == ""
    assert fix_double_escaped_entities("le 24&amp;nbsp;juillet") == "le 24\xa0juillet"
    assert fix_double_escaped_entities("directive &amp;quot;relative&amp;#8217;") == "directive \"relative’"
    assert fix_double_escaped_entities("&amp;lt;br&amp;gt;") == "&lt;br&gt;"  # stays text, never a tag
    assert fix_double_escaped_entities("A &amp; B &amp;inconnu;") == "A &amp; B &amp;inconnu;"
