"""Read-only access to the JORF corpus: the only module that reads `jorf.sqlite` (ADR 0004, 0009).

Texts published in the Journal officiel: one version per text, a publication date, neither state nor validity.
The consolidated version of a text or article (LEGI) is given by its identifier; its state and validity dates
are read in the LEGI corpus when it is loaded (`legi`), never in the JORF XML.
"""

from legiclone.importers.jorf import FTS_SCHEMA_VERSION, JORF_INDEXES, JorfImportError, read_corpus
from legiclone.models import (
    Document, Journal, JournalEntry, LegiVersion, Link, PublishedArticle, PublishedArticleHit, PublishedSection,
    PublishedText, PublishedTextHit, PublishedTocEntry, SectionRef, TocNode,
)
from legiclone.store.decisions import BaseStore, page
from legiclone.store.legi import SEARCH_COUNT_CAP, count_capped
from legiclone.store.search import between, equal, order_by
from legiclone.text import html_to_text

_TEXT_COLS = ("id, nature, num, nor, titre, titre_full, date_texte, date_publi, autorite, ministere, id_eli,"
              " notice, visas, signataires, tp, abro, rect")
_HIT_COLS = "id, nature, num, nor, coalesce(titre_full, titre), date_publi"
_JOURNAL_COLS = "id, titre, num, date_publi, id_eli"
_BATCH = 500  # stay below SQLite's limit on bound parameters


class JorfStore(BaseStore):
    """Read-only JORF corpus: `jorf.sqlite` and, for search, `jorf-fts.sqlite`."""

    kind = "published"  # published texts (ADR 0009)
    read_corpus = staticmethod(read_corpus)
    indexes = tuple(JORF_INDEXES)
    fts_schema_version = FTS_SCHEMA_VERSION
    import_error = JorfImportError
    document_table = "textes"
    document_label = "textes"

    def __init__(self, db_path, fts_path=None):
        super().__init__(db_path, fts_path)
        self.legi = None  # LegiStore, set by `Library` when LEGI is loaded too
        self._natures = None

    # Common model (ADR 0005)

    def document(self, document_id):
        """Summary of a text (JORFTEXT…), an article (JORFARTI…) or a Journal officiel (JORFCONT…), or None."""
        fonds, corpus_date = self.corpus.fonds, self.corpus.corpus_date
        if document_id.startswith("JORFTEXT"):
            row = self._db.execute("SELECT id, coalesce(titre_full, titre), nature, date_publi FROM textes"
                                   " WHERE id = ?", (document_id,)).fetchone()
            return Document(fonds, row[0], "texte", row[1], row[2], row[3], corpus_date) if row else None
        if document_id.startswith("JORFARTI"):
            row = self._db.execute(
                "SELECT a.id, a.num, coalesce(t.titre_full, t.titre), t.date_publi"
                " FROM articles a LEFT JOIN textes t ON t.id = a.cid WHERE a.id = ?", (document_id,)).fetchone()
            if row is None:
                return None
            id_, num, text_title, date = row
            title = f"{text_title}, article {num}" if text_title and num else text_title or num
            return Document(fonds, id_, "article", title, "ARTICLE", date, corpus_date)
        if document_id.startswith("JORFCONT"):
            j = self.journal(document_id, entries=False)
            return Document(fonds, j.id, "journal", j.title, "JO", j.date, corpus_date) if j else None
        return None

    # Texts

    def text(self, text_id):
        """The text `text_id` (JORFTEXT…), or None."""
        row = self._db.execute(f"SELECT {_TEXT_COLS} FROM textes WHERE id = ?", (text_id,)).fetchone()
        if row is None:
            return None
        (id_, nature, num, nor, titre, titre_full, date_texte, date_publi, autorite, ministere, eli,
         notice, visas, signataires, tp, abro, rect) = row
        journal = self._db.execute(
            "SELECT c.id, c.titre FROM conteneurs_sommaires cs JOIN conteneurs c ON c.id = cs.conteneur"
            " WHERE cs.texte_id = ? ORDER BY c.date_publi IS NULL, c.date_publi LIMIT 1", (id_,)).fetchone()
        return PublishedText(
            id_, nature, num, nor, titre, titre_full, date_texte, date_publi, *(journal or (None, None)),
            autorite, ministere, eli, html_to_text(notice), html_to_text(visas), html_to_text(signataires),
            html_to_text(tp), html_to_text(abro), html_to_text(rect), self._legi_versions(id_),
        )

    def find_texts(self, nor=None, num=None, nature=None, date=None, limit=20, offset=0):
        """Texts matching every criterion given (NOR, number, nature, publication date), most recent first.

        Without criterion: the most recently published texts.
        """
        where, args = [], []
        for column, value in (("nor", nor), ("num", num), ("nature", nature), ("date_publi", date)):
            if value:
                where.append(f"{column} = ?")
                args.append(value.strip().upper() if column in ("nor", "nature") else value.strip())
        sql = f"SELECT {_HIT_COLS} FROM textes"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY date_publi DESC, id DESC LIMIT ? OFFSET ?"  # NULL dates last (lc_textes_date_id)
        return [PublishedTextHit(*r, "") for r in self._db.execute(sql, (*args, *page(limit, offset)))]

    def natures(self):
        """Natures of the texts of the corpus, sorted (computed once)."""
        if self._natures is None:
            self._natures = [r[0] for r in self._db.execute(
                "SELECT DISTINCT nature FROM textes WHERE nature IS NOT NULL ORDER BY nature")]
        return self._natures

    # Articles and table of contents

    def article(self, article_id):
        """The article `article_id` (JORFARTI…), or None."""
        return self.articles([article_id]).get(article_id)

    def articles(self, article_ids):
        """{id: PublishedArticle} for the articles `article_ids`; unknown ids are left out."""
        ids = list(dict.fromkeys(article_ids))
        rows = []
        for i in range(0, len(ids), _BATCH):
            batch = ids[i:i + _BATCH]
            rows += self._db.execute(
                f"SELECT id, cid, num, id_eli, contenu FROM articles WHERE id IN ({','.join('?' * len(batch))})",
                batch).fetchall()
        cids = {r[1] for r in rows}
        texts = self._text_heads(cids)
        sections = self._article_sections(cids)
        return {
            id_: PublishedArticle(id_, cid, num, *texts.get(cid, (None, None)), sections.get(id_), eli,
                                  html_to_text(contenu), self._legi_versions(id_))
            for id_, cid, num, eli, contenu in rows
        }

    def toc(self, cid, parent=None):
        """Entries of the table of contents of text `cid` below section `parent` (None: first level)."""
        if parent is None:
            where, args = "s.cid = ? AND s.parent IS NULL", (cid,)
        else:
            where, args = "s.parent = ?", (parent,)
        rows = self._db.execute(
            "SELECT s.element, s.num, sec.titre, s.parent FROM sommaires s"
            f" LEFT JOIN sections sec ON sec.id = s.element WHERE {where} ORDER BY s.position", args)
        return [PublishedTocEntry("section" if element.startswith("JORFSCTA") else "article",
                                  element, num, _strip(title), parent_)
                for element, num, title, parent_ in rows]

    def toc_tree(self, cid, parent=None, articles=True):
        """The table of contents of text `cid` below `parent` (None: whole text), as `TocNode`s."""
        seen = {parent}

        def walk(parent_id):
            nodes = []
            for entry in self.toc(cid, parent_id):
                if entry.kind == "article":
                    if articles:
                        nodes.append(TocNode(entry, ()))
                elif entry.id not in seen:  # guards against a cycle in the data
                    seen.add(entry.id)
                    nodes.append(TocNode(entry, walk(entry.id)))
            return tuple(nodes)

        return walk(parent)

    def article_ids(self, cid, section=None):
        """Ids of the articles of text `cid` (or of its section `section`), in reading order.

        For the whole text, articles the table of contents does not reach come last.
        """
        ids = list(dict.fromkeys(tree_article_ids(self.toc_tree(cid, section))))
        if section is None:
            known = set(ids)
            ids += [r[0] for r in self._db.execute("SELECT id FROM articles WHERE cid = ? ORDER BY id", (cid,))
                    if r[0] not in known]
        return ids

    def text_articles(self, cid, section=None, limit=100, offset=0):
        """Articles of text `cid` (or of its section `section`), in reading order, with their text."""
        limit, offset = page(limit, offset)
        ids = self.article_ids(cid, section)[offset:offset + limit]
        found = self.articles(ids)
        return [found[i] for i in ids if i in found]

    def section(self, section_id):
        """The section `section_id` (JORFSCTA…) with its parent sections, or None."""
        row = self._db.execute("SELECT id, cid, titre FROM sections WHERE id = ?", (section_id,)).fetchone()
        if row is None:
            return None
        id_, cid, title = row
        parents = {e: p for e, p in self._db.execute(
            "SELECT element, parent FROM sommaires WHERE parent IN (SELECT id FROM sections WHERE cid = ?)", (cid,))}
        ancestors, seen, parent = [], {id_}, parents.get(id_)
        while parent and parent not in seen:  # `seen` guards against a cycle in the data
            seen.add(parent)
            p = self._db.execute("SELECT titre FROM sections WHERE id = ?", (parent,)).fetchone()
            ancestors.append(SectionRef(parent, None, _strip(p[0]) if p else None))
            parent = parents.get(parent)
        return PublishedSection(id_, cid, _strip(title), tuple(reversed(ancestors)))

    # Links and consolidated versions

    def links(self, text_id):
        """Links declared by text `text_id` (JORFTEXT…), as in the DILA file: `source` first."""
        rows = self._db.execute(
            "SELECT sens, typelien, dst_id, dst_cid, dst_titre FROM liens WHERE src_id = ? ORDER BY rowid",
            (text_id,))
        links = [Link(sens or "source", typelien, dst_id, dst_cid, dst_titre)
                 for sens, typelien, dst_id, dst_cid, dst_titre in rows]
        return sorted(links, key=lambda l: (l.direction != "source", l.link_type or ""))

    def _legi_versions(self, jorf_id):
        out = []
        for legi_id, num in self._db.execute(
                "SELECT legi_id, max(num) FROM versions_legi WHERE jorf_id = ? GROUP BY legi_id ORDER BY min(rowid)",
                (jorf_id,)).fetchall():
            obj = None
            if self.legi is not None:
                obj = (self.legi.article(legi_id) if legi_id.startswith("LEGIARTI")
                       else self.legi.text_version(legi_id))
            if obj is None:
                out.append(LegiVersion(legi_id, None, num, False, None, False, None, None, None))
            else:
                out.append(LegiVersion(legi_id, obj.cid, obj.num or num, True, obj.state, obj.state_inferred,
                                       obj.valid_from, obj.valid_until, self.legi.corpus.corpus_date))
        return tuple(out)

    # Journal officiel

    def journal(self, journal_id, entries=True):
        """The Journal officiel `journal_id` (JORFCONT…) with its table of contents, or None."""
        row = self._db.execute(f"SELECT {_JOURNAL_COLS} FROM conteneurs WHERE id = ?", (journal_id,)).fetchone()
        if row is None:
            return None
        if not entries:
            return Journal(*row)
        rows = self._db.execute(
            "SELECT cs.position, cs.parent_position, cs.niveau, cs.titre, cs.texte_id, t.id IS NOT NULL"
            " FROM conteneurs_sommaires cs LEFT JOIN textes t ON t.id = cs.texte_id"
            " WHERE cs.conteneur = ? ORDER BY cs.position", (journal_id,))
        return Journal(*row, tuple(JournalEntry(p, pp, lvl, _strip(title), text_id, bool(in_fonds))
                                   for p, pp, lvl, title, text_id, in_fonds in rows))

    def journals(self, date=None, limit=20, offset=0):
        """Journaux officiels (without their table of contents), most recent first; `date`: published that day."""
        sql, args = f"SELECT {_JOURNAL_COLS} FROM conteneurs", []
        if date:
            sql, args = sql + " WHERE date_publi = ?", [date]
        sql += " ORDER BY date_publi DESC, id DESC LIMIT ? OFFSET ?"  # NULL dates last
        return [Journal(*r) for r in self._db.execute(sql, (*args, *page(limit, offset)))]

    # Full-text search

    def search_texts(self, query, nature=None, limit=20, offset=0, *, date_from=None, date_to=None, sort=None):
        """Texts whose title or notice matches all terms of `query`, best first (or by publication date, `sort`).

        Filters: `nature`, `date_from`/`date_to` on the publication date (ADR 0012).
        """
        rows = self._search("SELECT id, snippet(textes_fts, -1, '**', '**', '…', 24) FROM textes_fts"
                            " WHERE textes_fts MATCH ?", query, _filters(None, nature, date_from, date_to),
                            sort, limit, offset)
        heads = {}
        ids = [r[0] for r in rows]
        if ids:
            heads = {r[0]: r for r in self._db.execute(
                f"SELECT {_HIT_COLS} FROM textes WHERE id IN ({','.join('?' * len(ids))})", ids)}
        return [PublishedTextHit(*heads[id_], excerpt) for id_, excerpt in rows if id_ in heads]

    def search_articles(self, query, cid=None, nature=None, limit=20, offset=0, *, date_from=None, date_to=None,
                        sort=None):
        """Articles matching all terms of `query`, best first (or by publication date, `sort`).

        Filters: text `cid`, nature of the text, `date_from`/`date_to` on the publication date.
        """
        rows = self._search("SELECT id, cid, num, date_publi, snippet(articles_fts, 1, '**', '**', '…', 24)"
                            " FROM articles_fts WHERE articles_fts MATCH ?",
                            query, _filters(cid, nature, date_from, date_to), sort, limit, offset)
        texts = self._text_heads({r[1] for r in rows})
        return [PublishedArticleHit(id_, cid_, num, texts.get(cid_, (None,))[0], date, excerpt)
                for id_, cid_, num, date, excerpt in rows]

    def search_texts_count(self, query, nature=None, cap=SEARCH_COUNT_CAP, *, date_from=None, date_to=None):
        """Number of texts `search_texts` would find, at most `cap + 1` (beyond: "cap+")."""
        sql, args = self._match("SELECT 1 FROM textes_fts WHERE textes_fts MATCH ?", query,
                                _filters(None, nature, date_from, date_to))
        return count_capped(self._fts, sql, args, cap)

    def search_articles_count(self, query, cid=None, nature=None, cap=SEARCH_COUNT_CAP, *, date_from=None,
                              date_to=None):
        """Number of articles `search_articles` would find, at most `cap + 1` (beyond: "cap+")."""
        sql, args = self._match("SELECT 1 FROM articles_fts WHERE articles_fts MATCH ?", query,
                                _filters(cid, nature, date_from, date_to))
        return count_capped(self._fts, sql, args, cap)

    # Internals

    def _search(self, sql, query, conditions, sort, limit, offset):
        sql, args = self._match(sql, query, conditions)
        sql += order_by(sort, "date_publi") + " LIMIT ? OFFSET ?"
        return self._fts.execute(sql, (*args, *page(limit, offset))).fetchall()

    def _text_heads(self, cids):
        """{cid: (title, publication date)} of texts `cids`."""
        cids, out = list(cids), {}
        for i in range(0, len(cids), _BATCH):
            batch = cids[i:i + _BATCH]
            out.update((r[0], r[1:]) for r in self._db.execute(
                "SELECT id, coalesce(titre_full, titre), date_publi FROM textes"
                f" WHERE id IN ({','.join('?' * len(batch))})", batch))
        return out

    def _article_sections(self, cids):
        """{article id: section directly containing it} for the articles of texts `cids`."""
        out = {}
        for cid in cids:
            out.update(self._db.execute(
                "SELECT element, parent FROM sommaires WHERE parent IN (SELECT id FROM sections WHERE cid = ?)"
                " AND element LIKE 'JORFARTI%'", (cid,)))
        return out


def tree_article_ids(nodes):
    """Ids of the articles of a tree of `TocNode`s, in reading order."""
    for node in nodes:
        if node.entry.kind == "article":
            yield node.entry.id
        else:
            yield from tree_article_ids(node.children)


def _strip(value):
    return value.strip() or None if value else None


def _filters(cid, nature, date_from, date_to):
    """Conditions of a JORF search: text `cid`, `nature`, publication date between `date_from` and `date_to`."""
    return [*equal("cid", cid), *equal("nature", nature), *between("date_publi", date_from, date_to)]
