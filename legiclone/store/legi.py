"""Read-only access to the LEGI corpus: the only module that reads legi.py's schema (ADR 0004).

It turns rows into core objects (`legiclone.models`): the `2999-01-01` sentinel becomes `None`,
an empty `etat` is inferred from the dates, HTML becomes plain text, `_*` columns stay hidden.
"""

import re
import sqlite3
import unicodedata
from datetime import date as Date

from legiclone.importers.legi import FTS_SCHEMA_VERSION, LEGI_INDEXES, LegiImportError, check_schema
from legiclone.models import (
    Article, ArticleHit, ArticleVersion, Document, Link, Section, SectionRef, Text, TextHit, TocEntry, TocNode,
)
from legiclone.store.search import ENDED_STATES, VALIDITIES, apply, between, equal, order_by
from legiclone.text import html_to_text

SENTINEL = "2999-01-01"
_VERSION_DATE = f"NULLIF(date_debut, '{SENTINEL}')"  # date a version came into force, in searches
MAX_LIMIT = 100
SEARCH_COUNT_CAP = 1000  # counts of search results stop beyond this (ADR 0010)

# legi.py stores links declared with `sens="cible"` swapped, with a passive `typelien`
# (TYPELIEN_MAP in legi/tar2sqlite.py, or `_R` appended). This map is its own inverse.
_REVERSED_TYPELIEN = {
    "ABROGATION": "ABROGE", "ANNULATION": "ANNULE", "CODIFICATION": "CODIFIE",
    "CONCORDANCE": "CONCORDE", "CREATION": "CREE", "DEPLACE": "DEPLACEMENT",
    "DISJOINT": "DISJONCTION", "MODIFICATION": "MODIFIE", "PEREMPTION": "PERIME",
    "RATIFICATION": "RATIFIE", "TRANSFERE": "TRANSFERT",
}
_REVERSED_TYPELIEN.update({v: k for k, v in _REVERSED_TYPELIEN.items()})

_QUERY_TERM_RE = re.compile(r'"([^"]*)"|(\S+)')
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


class SearchUnavailable(Exception):
    """The full-text index is missing or was built from another corpus (ADR 0006)."""


class LegiStore:
    """Read-only LEGI corpus: `legi.sqlite` and, for search, `legi-fts.sqlite`."""

    kind = "texts"  # versioned texts (ADR 0005)

    def __init__(self, db_path, fts_path=None):
        self._db = _connect_ro(db_path)
        try:
            self.corpus = check_schema(self._db)
            indexes = {r[0] for r in self._db.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
            if missing := sorted(set(LEGI_INDEXES) - indexes):
                raise LegiImportError(f"Index LegiClone manquants ({', '.join(missing)}) : relancer l'import.")
        except BaseException:
            self._db.close()
            raise
        self._fts = None
        self._fts_error = "Index plein texte absent."
        self._document_count = None
        self._natures = None
        if fts_path is not None:
            try:
                fts = _connect_ro(fts_path)
                meta = dict(fts.execute("SELECT key, value FROM meta"))
            except sqlite3.Error as e:
                self._fts_error = f"Index plein texte illisible : {e}"
            else:
                if meta.get("fts_schema_version") != str(FTS_SCHEMA_VERSION):
                    self._fts_error = "Index plein texte d'une version inattendue : relancer l'import."
                elif meta.get("last_update") != self.corpus.last_update:
                    self._fts_error = (
                        f"Index plein texte construit sur le corpus {meta.get('last_update')}, "
                        f"base au {self.corpus.last_update} : relancer l'import."
                    )
                else:
                    self._fts, self._fts_error = fts, None
                if self._fts is None:
                    fts.close()

    @property
    def search_available(self):
        """True if the full-text index is present and matches the corpus."""
        return self._fts is not None

    def close(self):
        self._db.close()
        if self._fts is not None:
            self._fts.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # Common model (ADR 0005)

    def document(self, document_id):
        """Summary of an article version (LEGIARTI…) or a text version (LEGITEXT…), or None."""
        if document_id.startswith("LEGIARTI"):
            a = self.article(document_id)
            if a is None:
                return None
            title = f"{a.text_title}, article {a.num}" if a.text_title and a.num else a.text_title or a.num
            return Document(self.corpus.fonds, a.id, "article", title, "ARTICLE", a.valid_from,
                            self.corpus.corpus_date)
        if document_id.startswith("LEGITEXT"):
            t = self.text_version(document_id)
            if t is None:
                return None
            return Document(self.corpus.fonds, t.id, "texte", t.title or t.full_title, t.nature,
                            t.text_date, self.corpus.corpus_date)
        return None

    # Articles

    def article(self, article_id):
        """The article version `article_id` (LEGIARTI…), or None."""
        row = self._db.execute(f"SELECT {_ARTICLE_COLS} FROM articles WHERE id = ?", (article_id,)).fetchone()
        return self._article(row) if row else None

    def article_at(self, cid, num, at=None):
        """The version of article `num` of text `cid` in force at date `at` (default: today), or None."""
        at = _iso(at)
        row = self._db.execute(
            f"SELECT {_ARTICLE_COLS} FROM articles"
            "  WHERE cid = ? AND num = ? AND date_debut <= ? AND date_fin > ?"
            "  ORDER BY date_debut DESC LIMIT 1",
            (cid, num, at, at),
        ).fetchone()
        return self._article(row) if row else None

    def article_history(self, cid, num):
        """All versions of article `num` of text `cid`, oldest first."""
        rows = self._db.execute(
            "SELECT id, cid, num, etat, date_debut, date_fin FROM articles"
            "  WHERE cid = ? AND num = ? ORDER BY date_debut, id",
            (cid, num),
        )
        return [ArticleVersion(id_, cid_, num_, *self._validity(etat, debut, fin))
                for id_, cid_, num_, etat, debut, fin in rows]

    # Texts

    def text_version(self, text_id):
        """The text version `text_id` (LEGITEXT…), or None."""
        row = self._db.execute(f"SELECT {_TEXT_COLS} FROM textes_versions WHERE id = ?", (text_id,)).fetchone()
        return self._text(row) if row else None

    def text_at(self, cid, at=None):
        """The version of text `cid` (LEGITEXT of a code, JORFTEXT…) in force at date `at`, or None."""
        at = _iso(at)
        row = self._db.execute(
            f"SELECT {_TEXT_COLS} FROM textes_versions"
            "  WHERE cid = ? AND date_debut <= ? AND date_fin > ?"
            "  ORDER BY date_debut DESC LIMIT 1",
            (cid, at, at),
        ).fetchone()
        return self._text(row) if row else None

    def codes(self):
        """All codes (nature `CODE`), whatever their state, sorted by title."""
        rows = self._db.execute(f"SELECT {_TEXT_COLS} FROM textes_versions WHERE nature = 'CODE' ORDER BY titre")
        return sorted((self._text(r) for r in rows), key=lambda t: _sort_key(t.title or t.cid))

    def section(self, section_id, at=None):
        """The section `section_id` (LEGISCTA…) in force at date `at`, with its parent sections, or None.

        The tree is the dated one of `sommaires`: a section's place may change from one date to another.
        """
        at = _iso(at)
        row = self._section_row(section_id, at)
        if row is None:
            return None
        cid, parent, num, title, etat, debut, fin = row
        ancestors, seen = [], {section_id}
        while parent and parent not in seen:  # `seen` guards against a cycle in the data
            seen.add(parent)
            parent_row = self._section_row(parent, at)
            if parent_row is None:
                # Parent not dated in `sommaires` at that date: fall back on the undated `sections` table.
                fallback = self._db.execute("SELECT titre_ta, parent FROM sections WHERE id = ?", (parent,)).fetchone()
                p_title, p_parent = fallback or (None, None)
                ancestors.append(SectionRef(parent, None, _strip(p_title)))
                parent = p_parent or None
            else:
                ancestors.append(SectionRef(parent, parent_row[2], parent_row[3]))
                parent = parent_row[1]
        return Section(section_id, cid, num, title, *self._validity(etat, debut, fin), tuple(reversed(ancestors)))

    def _section_row(self, section_id, at):
        """(cid, parent, num, title, etat, debut, fin) of the place of `section_id` in force at `at`, or None."""
        row = self._db.execute(
            "SELECT s.cid, s.parent, s.num, sec.titre_ta, s.etat, s.debut, s.fin"
            "  FROM sommaires s LEFT JOIN sections sec ON sec.id = s.element"
            "  WHERE s.element = ? AND s.debut <= ? AND s.fin > ?"
            "  ORDER BY s.debut DESC LIMIT 1",
            (section_id, at, at),
        ).fetchone()
        if row is None:
            return None
        cid, parent, num, title, etat, debut, fin = row
        return cid, parent or None, num or None, _strip(title), etat, debut, fin

    def toc(self, cid, parent=None, at=None):
        """Entries of the table of contents of text `cid` in force at date `at`.

        `parent` is a section (LEGISCTA…); None gives the first level of the text.
        """
        at = _iso(at)
        if parent is None:
            version = self.text_at(cid, at)
            if version is None:
                return []
            where, args = "s.cid = ? AND s.parent IS NULL AND s._source = ?", (cid, f"struct/{version.id}")
        else:
            where, args = "s.cid = ? AND s.parent = ?", (cid, parent)
        rows = self._db.execute(
            "SELECT s.element, s.num, sec.titre_ta, s.position, s.etat, s.debut, s.fin"
            "  FROM sommaires s LEFT JOIN sections sec ON sec.id = s.element"
            f" WHERE {where} AND s.debut <= ? AND s.fin > ?"
            "  ORDER BY s.position, s.debut",
            (*args, at, at),
        )
        return [
            TocEntry(
                "article" if element.startswith("LEGIARTI") else "section",
                element, num, title.strip() if title else None, position,
                *self._validity(etat, debut, fin),
            )
            for element, num, title, position, etat, debut, fin in rows
        ]

    def toc_tree(self, cid, parent=None, at=None, articles=True):
        """The table of contents of text `cid` below `parent` (None: whole text) at date `at`, as a tree.

        With `articles=False`, only sections are kept (and walked through).
        """
        at = _iso(at)
        seen = {parent}

        def walk(parent_id):
            nodes = []
            for entry in self.toc(cid, parent_id, at):
                if entry.kind == "article":
                    if articles:
                        nodes.append(TocNode(entry, ()))
                elif entry.id not in seen:  # guards against a cycle in the data
                    seen.add(entry.id)
                    nodes.append(TocNode(entry, walk(entry.id)))
            return tuple(nodes)

        return walk(parent)

    def articles(self, article_ids):
        """{id: Article} for the article versions `article_ids` (LEGIARTI…); unknown ids are left out."""
        ids = list(dict.fromkeys(article_ids))
        rows = []
        for i in range(0, len(ids), 500):  # stay below SQLite's limit on bound parameters
            batch = ids[i:i + 500]
            rows += self._db.execute(
                f"SELECT {_ARTICLE_COLS} FROM articles WHERE id IN ({','.join('?' * len(batch))})", batch
            ).fetchall()
        titles = self._text_titles({r[1] for r in rows})
        return {r[0]: self._article(r, titles) for r in rows}

    # Links

    def links(self, object_id):
        """Links of an article or text version, as `source` then `cible`, deduplicated.

        A link may be recorded in the file of either object, or both: the four cases are merged.
        """
        rows = self._db.execute(
            # Declared by object_id, sens="source".
            "SELECT 'source', typelien, 0, dst_id, dst_cid, dst_titre FROM liens WHERE src_id = ?1 AND NOT _reversed"
            # Declared by the other object, sens="cible": object_id is the source.
            " UNION ALL SELECT 'source', typelien, 1, dst_id, NULL, NULL FROM liens WHERE src_id = ?1 AND _reversed"
            # Declared by the other object, sens="source": object_id is the target.
            " UNION ALL SELECT 'cible', typelien, 0, src_id, NULL, NULL FROM liens WHERE dst_id = ?1 AND NOT _reversed"
            # Declared by object_id, sens="cible".
            " UNION ALL SELECT 'cible', typelien, 1, src_id, NULL, NULL FROM liens WHERE dst_id = ?1 AND _reversed",
            (object_id,),
        )
        links = {}
        for direction, typelien, reversed_, other, other_cid, title in rows:
            if reversed_:
                typelien = _dila_typelien(typelien)
            other = other or None
            # Links without target id (e.g. "Loi 1804-02-07") are told apart by their title.
            key = (direction, typelien, other, None if other else title)
            known = links.get(key)
            if known is None or (known.other_cid is None and other_cid):
                links[key] = Link(direction, typelien, other, other_cid or None, title or None)
        return sorted(links.values(), key=lambda l: (l.direction != "source", l.link_type, l.other_id or ""))

    # Full-text search

    def search_articles(self, query, cid=None, state=None, at=None, limit=20, offset=0, *, nature=None,
                        validity=None, date_from=None, date_to=None, sort=None):
        """Article versions matching all terms of `query`, best first (or by date, `sort`).

        Filters: text `cid`, DILA `state`, `nature` of the text, `validity` at date `at` (`_validity_filter`),
        and `date_from`/`date_to` on the date the version came into force (ADR 0012).
        """
        sql = ("SELECT id, cid, num, etat, date_debut, date_fin,"
               " snippet(articles_fts, 0, '**', '**', '…', 24) FROM articles_fts WHERE articles_fts MATCH ?")
        rows = self._search(sql, query, self._article_filters(cid, state, at, nature, validity, date_from, date_to),
                            order_by(sort, _VERSION_DATE), limit, offset)
        titles = self._text_titles({r[1] for r in rows})
        return [ArticleHit(id_, cid_, num, titles.get(cid_), *self._validity(etat, debut, fin), excerpt)
                for id_, cid_, num, etat, debut, fin, excerpt in rows]

    def search_texts(self, query, nature=None, state=None, at=None, limit=20, offset=0, *, validity=None,
                     date_from=None, date_to=None, sort=None):
        """Text versions whose title matches all terms of `query`, best first (or by date of the text, `sort`).

        Filters: `nature`, DILA `state`, `validity` at date `at`, `date_from`/`date_to` on the date of the text.
        """
        sql = "SELECT id, cid, nature, titre, etat, date_debut, date_fin FROM textes_fts WHERE textes_fts MATCH ?"
        rows = self._search(sql, query, self._text_filters(nature, state, at, validity, date_from, date_to),
                            order_by(sort, "date_texte"), limit, offset)
        return [TextHit(id_, cid_, nature_, title, *self._validity(etat, debut, fin))
                for id_, cid_, nature_, title, etat, debut, fin in rows]

    def search_articles_count(self, query, cid=None, state=None, at=None, cap=SEARCH_COUNT_CAP, *, nature=None,
                              validity=None, date_from=None, date_to=None):
        """Number of article versions `search_articles` would find, at most `cap + 1` (beyond: "cap+")."""
        sql, args = self._match("SELECT 1 FROM articles_fts WHERE articles_fts MATCH ?", query,
                                self._article_filters(cid, state, at, nature, validity, date_from, date_to))
        return count_capped(self._fts, sql, args, cap)

    def search_texts_count(self, query, nature=None, state=None, at=None, cap=SEARCH_COUNT_CAP, *, validity=None,
                           date_from=None, date_to=None):
        """Number of text versions `search_texts` would find, at most `cap + 1` (beyond: "cap+")."""
        sql, args = self._match("SELECT 1 FROM textes_fts WHERE textes_fts MATCH ?", query,
                                self._text_filters(nature, state, at, validity, date_from, date_to))
        return count_capped(self._fts, sql, args, cap)

    def natures(self):
        """(nature, number of texts), most frequent first; computed once."""
        if self._natures is None:
            self._natures = self._db.execute(
                "SELECT nature, count(DISTINCT cid) FROM textes_versions WHERE nature IS NOT NULL AND nature != ''"
                " GROUP BY nature ORDER BY count(DISTINCT cid) DESC, nature").fetchall()
        return self._natures

    # Summary of the corpus

    document_label = "textes"  # what `document_count` counts, in the web pages

    def document_count(self):
        """Number of texts (distinct `cid`: codes, laws, decrees…), whatever their versions; computed once."""
        if self._document_count is None:
            self._document_count = self._db.execute("SELECT count(DISTINCT cid) FROM textes_versions").fetchone()[0]
        return self._document_count

    # Internals

    def _article_filters(self, cid, state, at, nature, validity, date_from, date_to):
        return [*equal("cid", cid), *equal("etat", state), *equal("nature", nature),
                *self._validity_filter(validity, at), *between(_VERSION_DATE, date_from, date_to)]

    def _text_filters(self, nature, state, at, validity, date_from, date_to):
        return [*equal("nature", nature), *equal("etat", state), *self._validity_filter(validity, at),
                *between("date_texte", date_from, date_to)]

    @staticmethod
    def _validity_filter(validity, at):
        """Conditions on the validity of the versions found, at date `at` (default: today), ADR 0012.

        `in_force`: versions in force at `at`; `repealed`: versions that ended for good before `at` (the text or
        article is no longer in force, see `ENDED_STATES`); `all`: every version. None: `in_force` if `at` is given,
        else `all` (behaviour before the filter existed).
        """
        if validity is None:
            validity = "all" if at is None else "in_force"
        if validity not in VALIDITIES:
            raise ValueError(f"Vigueur inconnue : {validity!r} (valeurs : {', '.join(VALIDITIES)}).")
        if validity == "all":
            return []
        at = _iso(at)
        if validity == "in_force":
            return [("date_debut <= ? AND date_fin > ?", [at, at])]
        return [(f"date_fin <= ? AND etat IN ({', '.join('?' * len(ENDED_STATES))})", [at, *ENDED_STATES])]

    def _match(self, sql, query, conditions):
        """`sql` (ending with `MATCH ?`) and its arguments, with the `conditions` of a search."""
        if self._fts is None:
            raise SearchUnavailable(self._fts_error)
        return apply(sql, [fts_query(query)], conditions)

    def _search(self, sql, query, conditions, order, limit, offset):
        sql, args = self._match(sql, query, conditions)
        sql += order + " LIMIT ? OFFSET ?"
        args += [max(1, min(int(limit), MAX_LIMIT)), max(0, int(offset))]
        return self._fts.execute(sql, args).fetchall()

    def _validity(self, etat, debut, fin):
        """(state, state_inferred, valid_from, valid_until) with the sentinel removed."""
        valid_from = None if debut in (None, "", SENTINEL) else debut
        valid_until = None if fin in (None, "", SENTINEL) else fin
        if etat:
            return etat, False, valid_from, valid_until
        if valid_from is None or valid_until is not None:
            # Both dates unknown, or ended: MODIFIE and ABROGE cannot be told apart.
            return None, False, valid_from, valid_until
        state = "VIGUEUR" if valid_from <= self.corpus.corpus_date else "VIGUEUR_DIFF"
        return state, True, valid_from, valid_until

    def _article(self, row, titles=None):
        id_, cid, num, etat, debut, fin, section, bloc, nota = row
        if titles is None:
            titles = self._text_titles({cid})
        return Article(
            id_, cid, num, *self._validity(etat, debut, fin),
            text_title=titles.get(cid), section_id=section,
            text=html_to_text(bloc), note=html_to_text(nota),
        )

    def _text(self, row):
        id_, cid, nature, num, nor, titre, titrefull, date_texte, date_publi, etat, debut, fin = row
        return Text(id_, cid, nature, num, nor or None, titre, titrefull or None,
                    _date_or_none(date_texte), _date_or_none(date_publi), *self._validity(etat, debut, fin))

    def _text_titles(self, cids):
        """Short title of each text `cid`, taken from its latest version."""
        titles = {}
        for cid in cids:
            row = self._db.execute(
                "SELECT titre FROM textes_versions WHERE cid = ? ORDER BY date_debut DESC LIMIT 1", (cid,)
            ).fetchone()
            if row:
                titles[cid] = row[0]
        return titles


_ARTICLE_COLS = "id, cid, num, etat, date_debut, date_fin, section, bloc_textuel, nota"
_TEXT_COLS = "id, cid, nature, num, nor, titre, titrefull, date_texte, date_publi, etat, date_debut, date_fin"


def fts_query(query):
    """Turn user input into a safe FTS5 query: every word or "quoted phrase" must match.

    FTS5 operators typed by the user are matched as plain words, never interpreted.
    """
    terms = []
    for phrase, word in _QUERY_TERM_RE.findall(query or ""):
        term = (phrase or word).strip()
        if term:
            terms.append('"' + term.replace('"', '""') + '"')
    if not terms:
        raise ValueError("Recherche vide.")
    return " ".join(terms)


def count_capped(conn, sql, args, cap=SEARCH_COUNT_CAP):
    """Number of rows of `sql`, counted up to `cap + 1` only: more than `cap` reads as "cap+" (ADR 0010)."""
    cap = max(0, int(cap))
    return conn.execute(f"SELECT count(*) FROM ({sql} LIMIT ?)", [*args, cap + 1]).fetchone()[0]


def _connect_ro(path):
    # check_same_thread=False: read-only connections, shared by the threads of a web server.
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)


def _iso(at):
    """Validate a date (`date`, `AAAA-MM-JJ` or None for today) and return it as `AAAA-MM-JJ`."""
    if at is None:
        return Date.today().isoformat()
    if isinstance(at, Date):
        return at.isoformat()
    if isinstance(at, str) and _DATE_RE.fullmatch(at):
        try:
            Date.fromisoformat(at)  # rejects 2020-02-30
        except ValueError:
            pass
        else:
            return at
    raise ValueError(f"Date invalide : {at!r} (format attendu AAAA-MM-JJ).")


def _dila_typelien(stored):
    """The DILA `typelien` of a link that legi.py stored reversed."""
    if stored in _REVERSED_TYPELIEN:
        return _REVERSED_TYPELIEN[stored]
    return stored.removesuffix("_R")


def _date_or_none(value):
    return None if value in (None, "", SENTINEL) else value


def _strip(title):
    return title.strip() or None if title else None


def _sort_key(title):
    """Sort key ignoring case and accents (« Code électoral » before « Code forestier »)."""
    return unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().casefold()
