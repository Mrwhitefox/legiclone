from legiclone.text import html_to_text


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
