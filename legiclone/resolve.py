"""Identifiers typed in the search bar: the web page of the document they designate (ADR 0010).

`resolve(library, text)` returns the URL of the page, or None when `text` is to be searched as ordinary words.
Detection rule, deliberately cautious (after `strip`, case ignored):

- DILA identifiers, prefix + 12 digits: `LEGIARTI`, `LEGITEXT`, `LEGISCTA`, `JORFTEXT`, `JORFARTI`, `JORFCONT`,
  `JURITEXT` (CASS), `CETATEXT` (JADE), `CONSTEXT` (CONSTIT); only if the object exists in a fonds loaded.
  A `JORFTEXT…` absent from JORF may still be the `cid` of a LEGI text in force today.
- NOR (`^[A-Z]{4}\\d{7}[A-Z]$`): a JORF text, if exactly one has this NOR.
- Decision numbers, resolved only if they designate exactly one decision, all fonds of decisions taken together:
  - ECLI (`ECLI:…`);
  - pourvoi (CASS): `\\d{2}-\\d{2}\\.?\\d{3}` (`07-21.881`, `07-21881`);
  - application number (JADE): 6 or 7 digits (`333713`), or court of appeal format `\\d{2}[A-Z]{2}\\d{5}` (`26NT02677`);
  - CONSTIT number **with its nature**: `\\d{2,4}-\\d+ NATURE` (`2010-1 QPC`, `71-44 DC`).

A bare number of 1 to 5 digits (« 1240 »), a CONSTIT number without nature (« 2010-1 ») or any word is never an
identifier: it is searched. Fonds not loaded are ignored.
"""

import re
from urllib.parse import quote

_DILA_ID_RE = re.compile(r"(LEGI(?:ARTI|TEXT|SCTA)|JORF(?:TEXT|ARTI|CONT)|JURITEXT|CETATEXT|CONSTEXT)\d{12}")
_NOR_RE = re.compile(r"[A-Z]{4}\d{7}[A-Z]")
_DECISION_NUMBER_RES = (
    re.compile(r"ECLI:[A-Z]{2}:\S+"),
    re.compile(r"\d{2}-\d{2}\.?\d{3}"),  # pourvoi
    re.compile(r"\d{6,7}"),  # application number, Conseil d'État
    re.compile(r"\d{2}[A-Z]{2}\d{5}"),  # application number, court of appeal
    re.compile(r"\d{2,4}-\d{1,5}\s+[A-Z][A-Z0-9]*"),  # CONSTIT number and nature
)
_JORF_PATHS = {"JORFTEXT": "textes", "JORFARTI": "articles", "JORFCONT": "jo"}
_DECISION_FONDS = {"JURITEXT": "cass", "CETATEXT": "jade", "CONSTEXT": "constit"}


def resolve(library, text):
    """URL of the web page of the document `text` designates (identifier, NOR, decision number), or None."""
    key = " ".join((text or "").split()).upper()
    if not key:
        return None
    if _DILA_ID_RE.fullmatch(key):
        return object_href(library, key)
    if _NOR_RE.fullmatch(key):
        return _nor_href(library, key)
    if any(r.fullmatch(key) for r in _DECISION_NUMBER_RES):
        return _decision_number_href(library, key)
    return None


def object_href(library, object_id):
    """URL of the DILA object `object_id` in a fonds loaded, or None: never a link to a missing page."""
    if not object_id:
        return None
    prefix = object_id[:8]
    if prefix in _JORF_PATHS:
        jorf = library.get("jorf")
        if jorf is not None and jorf.document(object_id):
            return f"/jorf/{_JORF_PATHS[prefix]}/{quote(object_id, safe='')}"
        if prefix == "JORFTEXT":
            return _legi_text_href(library.get("legi"), object_id)  # cid of a LEGI text
        return None
    if prefix in _DECISION_FONDS:
        store = library.get(_DECISION_FONDS[prefix])
        if store is not None and store.document(object_id):
            return f"/{store.corpus.key}/decisions/{quote(object_id, safe='')}"
        return None
    legi = library.get("legi")
    if legi is None:
        return None
    if prefix == "LEGIARTI":
        return f"/legi/articles/{quote(object_id, safe='')}" if legi.article(object_id) else None
    if prefix == "LEGITEXT":
        version = legi.text_version(object_id)
        if version is None:
            return None
        href = f"/legi/textes/{quote(version.cid, safe='')}"
        if legi.text_at(version.cid) is None and version.valid_from:
            href += f"?date={version.valid_from}"  # not in force today: the page of this version
        return href
    if prefix == "LEGISCTA":
        section = legi.section(object_id)  # in force today
        if section is None:
            return None
        return f"/legi/textes/{quote(section.cid, safe='')}?section={quote(object_id, safe='')}"
    return None


def _legi_text_href(legi, cid):
    if legi is None or legi.text_at(cid) is None:
        return None
    return f"/legi/textes/{quote(cid, safe='')}"


def _nor_href(library, nor):
    jorf = library.get("jorf")
    if jorf is None:
        return None
    hits = jorf.find_texts(nor=nor, limit=2)
    return f"/jorf/textes/{quote(hits[0].id, safe='')}" if len(hits) == 1 else None


def _decision_number_href(library, number):
    found = []
    for store in library.stores():
        if store.kind == "decisions":
            found += [(store.corpus.key, h.id) for h in store.decisions_by_number(number)]
            if len(found) > 1:
                return None
    if len(found) != 1:
        return None
    key, id_ = found[0]
    return f"/{key}/decisions/{quote(id_, safe='')}"
