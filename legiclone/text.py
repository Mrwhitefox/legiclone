"""Conversion of DILA HTML blocks (`bloc_textuel`, `nota`, …) to plain text.

Shared by indexing, display and AI output (ADR 0006): the search must run on the text that is shown.
The legal content is never altered: only markup is removed and whitespace normalised.
"""

import re
from html import escape, unescape

from lxml import html

# Elements after which a line break is inserted.
_BLOCK_TAGS = {
    "p", "div", "br", "li", "tr", "table", "blockquote", "pre",
    "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "dl", "dt", "dd",
}
_CELL_TAGS = {"td", "th"}
_SPACES_RE = re.compile(r"[ \t\r\f\v ]+")


def html_to_text(fragment):
    """Return the plain text of an HTML fragment, one paragraph per line.

    Table cells are separated by " | ", rows by a line break. Returns "" for empty input.
    """
    if fragment is None or not fragment.strip():
        return ""
    root = html.fragment_fromstring(fragment, create_parent="div")
    parts = []
    _walk(root, parts)
    lines = (_SPACES_RE.sub(" ", line).strip() for line in "".join(parts).split("\n"))
    return "\n".join(line for line in lines if line)


def _walk(element, parts):
    if not isinstance(element.tag, str):  # comments, processing instructions
        if element.tail:
            parts.append(element.tail)
        return
    tag = element.tag.lower()
    if tag in ("script", "style"):
        pass
    else:
        if element.text:
            parts.append(element.text)
        children = list(element)
        for i, child in enumerate(children):
            _walk(child, parts)
            if child.tag in _CELL_TAGS and i < len(children) - 1:
                parts.append(" | ")
    if tag in _BLOCK_TAGS:
        parts.append("\n")
    if element.tail:
        parts.append(element.tail)


_C1_RE = re.compile("[\u0080-\u009f]")


def fix_cp1252(value):
    """Replace C1 control characters (U+0080–U+009F) by the cp1252 character of the same byte.

    Some DILA files encode cp1252 punctuation as numeric entities (`&#133;` for "…", `&#156;` for "œ"),
    which XML reads as control characters. `&#143;` (undefined in cp1252) stands for a hyphen in JADE
    ("L.761&#143;1"). The other undefined bytes are left as they are. None stays None.
    """
    if not value:
        return value
    return _C1_RE.sub(_cp1252_char, value)


def _cp1252_char(match):
    if match.group(0) == "\x8f":
        return "-"
    try:
        return bytes([ord(match.group(0))]).decode("cp1252")
    except UnicodeDecodeError:
        return match.group(0)


_DOUBLE_ESCAPED_RE = re.compile(r"&amp;(#[0-9]+|#[xX][0-9a-fA-F]+|[a-zA-Z][a-zA-Z0-9]*);")


def fix_double_escaped_entities(value):
    """Repair HTML entities escaped twice (`&amp;nbsp;`) in an HTML fragment.

    Recent CONSTIT files (and a few JORF ones) contain `&amp;nbsp;`, `&amp;quot;`…, which browsers show
    literally. Each one is replaced by its character, re-escaped if needed (`&amp;lt;` becomes `&lt;`, never
    a tag). Unknown entities are left as they are. None stays None.
    """
    if not value:
        return value
    return _DOUBLE_ESCAPED_RE.sub(_unescape_entity, value)


def _unescape_entity(match):
    entity = f"&{match.group(1)};"
    char = unescape(entity)
    return match.group(0) if char == entity else escape(char, quote=False)
