"""Core objects, independent of legi.py's schema and of any interface (ADR 0003, 0004).

Dates are ISO strings (`AAAA-MM-JJ`), kept as in the DILA data. `None` as `valid_until` means
"no end of validity" (DILA sentinel `2999-01-01`); `None` as `valid_from` means unknown.
`state` is the DILA `etat` value (`VIGUEUR`, `MODIFIE`, `ABROGE`…). When DILA leaves it empty, it is
inferred from the dates if possible (`state_inferred = True`), otherwise it is `None` (unknown).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class CorpusInfo:
    fonds: str
    last_update: str  # DILA export timestamp, `AAAAMMJJ-HHMMSS`
    schema_version: int

    @property
    def corpus_date(self):
        """Corpus date to display, `AAAA-MM-JJ`."""
        d = self.last_update
        return f"{d[0:4]}-{d[4:6]}-{d[6:8]}"

    @property
    def key(self):
        """Fonds key used in URLs and file names, e.g. `legi`."""
        return self.fonds.lower()

    @property
    def source(self):
        """Source to quote in every response."""
        return f"DILA, fonds {self.fonds} (open data Légifrance), corpus du {self.corpus_date}"


@dataclass(frozen=True)
class Document:
    """Summary common to every fonds (ADR 0005), whatever the kind of object.

    Versioned texts (LEGI, JORF) are detailed by `Text` and `Article`; decisions (CASS, JADE, CONSTIT)
    will have their own specialisation. `date` is the reference date: signature date of a text,
    start of validity of an article version, date of a decision.
    """

    fonds: str  # "LEGI"…
    id: str  # DILA identifier: LEGIARTI…, LEGITEXT…
    kind: str  # "article", "texte", "decision"
    title: str | None
    nature: str | None
    date: str | None
    corpus_date: str


@dataclass(frozen=True)
class ArticleVersion:
    id: str  # LEGIARTI…
    cid: str  # text the article belongs to (LEGITEXT for codes, JORFTEXT for other texts)
    num: str | None
    state: str | None
    state_inferred: bool
    valid_from: str | None
    valid_until: str | None


@dataclass(frozen=True)
class Article(ArticleVersion):
    text_title: str | None  # e.g. "Code civil"
    section_id: str | None  # LEGISCTA…
    text: str  # plain text, see legiclone.text
    note: str  # plain text of the DILA "nota", "" if none


@dataclass(frozen=True)
class Text:
    id: str  # LEGITEXT… of this version
    cid: str
    nature: str | None
    num: str | None
    nor: str | None
    title: str | None
    full_title: str | None
    text_date: str | None  # date de signature
    publication_date: str | None
    state: str | None
    state_inferred: bool
    valid_from: str | None
    valid_until: str | None


@dataclass(frozen=True)
class TocEntry:
    """An entry of a text's table of contents (sommaire), at a given place in the tree."""

    kind: str  # "section" or "article"
    id: str  # LEGISCTA… or LEGIARTI…
    num: str | None
    title: str | None  # section heading, None for articles
    position: int
    state: str | None
    state_inferred: bool
    valid_from: str | None
    valid_until: str | None


@dataclass(frozen=True)
class TocNode:
    """A table of contents entry with its sub-entries (empty for articles)."""

    entry: TocEntry
    children: tuple["TocNode", ...]


@dataclass(frozen=True)
class Link:
    """A link between two DILA objects, seen from the requested object.

    `direction` is "source" when the requested object is the origin of the link (it cites, modifies…
    `other_id`), "cible" when it is its target (it is cited, modified… by `other_id`).
    `link_type` is the DILA `typelien` (`CITATION`, `MODIFIE`, `CREATION`…).
    """

    direction: str
    link_type: str
    other_id: str | None
    other_cid: str | None
    other_title: str | None


@dataclass(frozen=True)
class ArticleHit:
    id: str
    cid: str
    num: str | None
    text_title: str | None
    state: str | None
    state_inferred: bool
    valid_from: str | None
    valid_until: str | None
    excerpt: str  # matched terms between `**`


@dataclass(frozen=True)
class TextHit:
    id: str
    cid: str
    nature: str | None
    title: str
    state: str | None
    state_inferred: bool
    valid_from: str | None
    valid_until: str | None


@dataclass(frozen=True)
class SectionRef:
    """A section among the ancestors of another one."""

    id: str  # LEGISCTA…
    num: str | None  # short label, e.g. "Livre III"
    title: str | None  # heading, e.g. "Livre III : Des différentes manières…"


@dataclass(frozen=True)
class Section:
    """A section of a text at a given date, with its parent sections (root first)."""

    id: str  # LEGISCTA…
    cid: str
    num: str | None
    title: str | None
    state: str | None
    state_inferred: bool
    valid_from: str | None
    valid_until: str | None
    ancestors: tuple[SectionRef, ...]  # from the first level of the text down to the direct parent


@dataclass(frozen=True)
class Decision:
    """A court decision (CONSTIT; later CASS, JADE): no state, no validity, a decision date (ADR 0005).

    Empty DILA fields are `None`. Texts are plain text (`legiclone.text`).
    """

    id: str  # CONSTEXT…
    court: str | None  # "Conseil constitutionnel"
    nature: str  # DC, QPC, AN…
    nature_label: str | None  # DILA "nature qualifiée"
    number: str  # as published, not unique: "61-1", "2022-5813 AN /", "93-1205 et autres"
    date: str  # decision date
    title: str | None
    solution: str | None  # "Conformité", "Non conformité partielle"…
    ecli: str | None
    nor: str | None
    journal_ref: str | None  # publication in the Journal officiel, free text
    court_url: str | None  # page on the court's website (reference only, never fetched)
    law_number: str | None  # law reviewed, e.g. "2023-270"
    law_date: str | None
    text: str
    referrals: str  # plain text of the referral (saisine), "" if none


@dataclass(frozen=True)
class DecisionHit:
    id: str
    nature: str
    number: str
    date: str
    title: str | None
    solution: str | None
    excerpt: str  # matched terms between `**`, "" when not a full-text hit
