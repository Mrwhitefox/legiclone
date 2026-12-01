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

    Versioned texts (LEGI) are detailed by `Text` and `Article`, published texts (JORF) by `PublishedText`
    and `PublishedArticle`, decisions (CASS, JADE, CONSTIT) by `Decision`. `date` is the reference date:
    signature date of a LEGI text, start of validity of an article version, publication date of a JORF object,
    date of a decision.
    """

    fonds: str  # "LEGI"…
    id: str  # DILA identifier: LEGIARTI…, LEGITEXT…
    kind: str  # "article", "texte", "journal", "decision"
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

    entry: TocEntry | PublishedTocEntry
    children: tuple[TocNode, ...]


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
class RelatedDecision:
    """A decision linked to another one by its procedural history (DILA `SUITE_PROCEDURALE`).

    `direction` is "source" when the requested decision points to the other one (usually the decision appealed),
    "cible" when another decision of the fonds points to it. `in_fonds` tells whether the other decision is
    in the same fonds (a court of appeal decision is not).
    """

    direction: str
    id: str  # JURITEXT…
    date: str | None
    title: str | None
    in_fonds: bool


@dataclass(frozen=True)
class Decision:
    """A court decision (CONSTIT, CASS, JADE): no state, no validity, a decision date (ADR 0005).

    Empty DILA fields are `None` (or `""`, `()` for texts and lists). Texts are plain text (`legiclone.text`).
    The fields after `text` exist only in some fonds and keep their default elsewhere.
    """

    id: str  # CONSTEXT…, JURITEXT…, CETATEXT…
    court: str | None  # "Conseil constitutionnel", "Cour de cassation", "Conseil d'État", "Tribunal des conflits"…
    nature: str | None  # DC, QPC, AN… (CONSTIT); ARRET, AVIS, ORDONNANCE… (CASS); None (JADE)
    nature_label: str | None  # DILA "nature qualifiée"
    number: str | None  # as published, not unique: "61-1", "2022-5813 AN /", "93-1205 et autres"; CASS: register number
    date: str | None  # decision date; None when unknown (JADE)
    title: str | None
    solution: str | None  # "Conformité", "Cassation", "Rejet"… free text
    ecli: str | None
    text: str
    # CONSTIT
    nor: str | None = None
    journal_ref: str | None = None  # publication in the Journal officiel, free text
    court_url: str | None = None  # page on the court's website (reference only, never fetched)
    law_number: str | None = None  # law reviewed, e.g. "2023-270"
    law_date: str | None = None
    referrals: str = ""  # plain text of the referral (saisine), "" if none
    # CASS
    formation: str | None = None  # CHAMBRE_CIVILE_1, ASSEMBLEE_PLENIERE…
    case_numbers: tuple[str, ...] = ()  # CASS: pourvois, without dot ("07-21881"); JADE: application numbers
    summary: str = ""  # headnotes (titrage and abstract), in order
    bulletin: str | None = None  # publication in the Bulletin, free text
    appealed_court: str | None = None  # decision appealed, free text
    appealed_date: str | None = None
    president: str | None = None
    advocate_general: str | None = None
    lawyers: str | None = None
    rapporteur: str | None = None
    cited_case_law: str = ""  # "Précédents jurisprudentiels", plain text
    cited_texts: tuple[str, ...] = ()  # texts applied, free text (never resolved to LEGI)
    related: tuple[RelatedDecision, ...] = ()
    # JADE
    degree: str | None = None  # CE, CAA, TA, TC
    appeal_type: str | None = None  # TYPE_REC: "Excès de pouvoir", "Plein contentieux"…, free text
    published: bool | None = None  # published in the Recueil Lebon
    recueil: str | None = None  # PUBLI_RECUEIL: A, B, C, C+
    public_rapporteur: str | None = None  # COMMISSAIRE_GVT (rapporteur public)


@dataclass(frozen=True)
class DecisionFilters:
    """Values accepted by the filters of a search in a fonds of decisions (ADR 0012); empty: filter not offered."""

    natures: tuple[str, ...]  # `nature` (JADE: degree)
    courts: tuple[str, ...]  # `court`
    formations: tuple[str, ...]  # `formation`


@dataclass(frozen=True)
class DecisionHit:
    id: str
    nature: str | None  # JADE: degree (CE, CAA, TA, TC)
    number: str | None  # CASS: pourvois, JADE: application numbers, comma-separated
    date: str | None  # None when unknown (JADE)
    title: str | None
    solution: str | None
    excerpt: str  # matched terms between `**`, "" when not a full-text hit


# Published texts (JORF, ADR 0009): a publication date, neither state nor validity dates.


@dataclass(frozen=True)
class LegiVersion:
    """The consolidated version (LEGI) of a JORF text or article, from the JORF `VERSIONS` block.

    State and validity dates are read in the LEGI corpus loaded alongside (`in_legi`), never in the JORF XML:
    they hold at `legi_corpus_date`. Without LEGI, or when LEGI does not know the id, they are `None`.
    """

    id: str  # LEGITEXT… or LEGIARTI…
    cid: str | None  # LEGI text the version belongs to (when found in LEGI)
    num: str | None
    in_legi: bool
    state: str | None
    state_inferred: bool
    valid_from: str | None
    valid_until: str | None
    legi_corpus_date: str | None


@dataclass(frozen=True)
class PublishedText:
    """A text published in the Journal officiel (JORF). Blocks are plain text, "" when absent."""

    id: str  # JORFTEXT…
    nature: str | None  # ARRETE, DECRET, LOI, AVIS…
    num: str | None
    nor: str | None
    title: str | None
    full_title: str | None
    signature_date: str | None
    publication_date: str | None  # reference date (ADR 0009)
    journal_id: str | None  # JORFCONT… of the Journal officiel that published it
    journal_title: str | None  # e.g. "JORF n°0279 du 29 novembre 2026"
    authority: str | None
    ministry: str | None
    eli: str | None
    notice: str
    visas: str
    signatories: str
    preparatory_work: str  # travaux préparatoires
    abrogation: str
    rectification: str
    legi: tuple[LegiVersion, ...]


@dataclass(frozen=True)
class PublishedArticle:
    id: str  # JORFARTI…
    cid: str  # JORFTEXT…
    num: str | None  # often None
    text_title: str | None
    publication_date: str | None
    section_id: str | None  # JORFSCTA… directly containing the article
    eli: str | None
    text: str
    legi: tuple[LegiVersion, ...]


@dataclass(frozen=True)
class PublishedTocEntry:
    """An entry of a JORF text's table of contents (no dates: one version per text)."""

    kind: str  # "section" or "article"
    id: str  # JORFSCTA… or JORFARTI…
    num: str | None
    title: str | None  # section heading, None for articles
    parent: str | None  # JORFSCTA…, None at the first level


@dataclass(frozen=True)
class PublishedSection:
    id: str  # JORFSCTA…
    cid: str
    title: str | None
    ancestors: tuple[SectionRef, ...]  # from the first level down to the direct parent


@dataclass(frozen=True)
class JournalEntry:
    """An entry of the table of contents of a Journal officiel: a heading (`text_id` None) or a text."""

    position: int
    parent_position: int | None  # heading containing the entry
    level: int | None
    title: str | None
    text_id: str | None  # JORFTEXT…
    in_fonds: bool  # the text is in the JORF corpus loaded


@dataclass(frozen=True)
class Journal:
    """An issue of the Journal officiel (JORF container)."""

    id: str  # JORFCONT…
    title: str | None
    num: str | None
    date: str | None  # publication date
    eli: str | None
    entries: tuple[JournalEntry, ...] = ()


@dataclass(frozen=True)
class PublishedTextHit:
    id: str
    nature: str | None
    num: str | None
    nor: str | None
    title: str | None
    publication_date: str | None
    excerpt: str  # matched terms between `**`, "" when not a full-text hit


@dataclass(frozen=True)
class PublishedArticleHit:
    id: str
    cid: str
    num: str | None
    text_title: str | None
    publication_date: str | None
    excerpt: str
