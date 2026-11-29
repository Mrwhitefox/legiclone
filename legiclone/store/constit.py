"""Read-only access to the CONSTIT corpus: the only module that reads `constit.sqlite` (ADR 0004, 0005).

Decisions have a decision date, neither state nor validity dates. HTML becomes plain text, `_*` columns stay hidden.
"""

import re

from legiclone.importers.constit import (
    CONSTIT_INDEXES, FTS_SCHEMA_VERSION, ConstitImportError, read_corpus,
)
from legiclone.models import Decision, DecisionHit, Document
from legiclone.store.decisions import DecisionStore, page
from legiclone.store.legi import SearchUnavailable, fts_query
from legiclone.text import html_to_text

_HIT_COLS = "id, nature, numero, date_dec, titre, solution"
_NATURE_RE = re.compile(r"^(.*\S)\s+([A-Za-z][A-Za-z0-9]*)$")


class ConstitStore(DecisionStore):
    """Read-only CONSTIT corpus: `constit.sqlite` and, for search, `constit-fts.sqlite`."""

    read_corpus = staticmethod(read_corpus)
    indexes = CONSTIT_INDEXES
    fts_schema_version = FTS_SCHEMA_VERSION
    import_error = ConstitImportError
    number_hint = "2010-1 QPC, 71-44 DC…"

    # Common model (ADR 0005)

    def document(self, document_id):
        """Summary of a decision (CONSTEXT…), or None."""
        row = self._db.execute("SELECT id, titre, nature, date_dec FROM decisions WHERE id = ?",
                               (document_id,)).fetchone()
        if row is None:
            return None
        id_, title, nature, date = row
        return Document(self.corpus.fonds, id_, "decision", title, nature, date, self.corpus.corpus_date)

    # Decisions

    def decision(self, decision_id):
        """The decision `decision_id` (CONSTEXT…), or None."""
        row = self._db.execute(
            "SELECT id, juridiction, nature, nature_qualifiee, numero, date_dec, titre, solution, ecli, nor,"
            " titre_jo, url_cc, loi_def_num, loi_def_date, contenu, saisines FROM decisions WHERE id = ?",
            (decision_id,),
        ).fetchone()
        if row is None:
            return None
        (id_, court, nature, nature_label, number, date, title, solution, ecli, nor, journal_ref, court_url,
         law_number, law_date, contenu, saisines) = row
        return Decision(
            id_, court, nature, nature_label, number, date, title, solution, ecli, html_to_text(contenu),
            nor=nor, journal_ref=journal_ref, court_url=court_url, law_number=law_number, law_date=law_date,
            referrals=html_to_text(saisines),
        )

    def decisions_by_number(self, number, nature=None):
        """Decisions numbered `number` ("2010-1", "2010-1 QPC", "93-1205"), most recent first.

        A number is not unique (same number for several natures, republished decisions): the result may hold
        several decisions. Exact matches first; otherwise, numbers starting with `number` followed by a space
        or a slash ("93-1205 et autres", "2026-1230/1231"), never "2010-10" for "2010-1".
        """
        number = " ".join((number or "").split())
        if not number:
            raise ValueError("Numéro de décision vide.")
        attempts = [(number, nature)]
        if nature is None and (m := _NATURE_RE.match(number)):
            attempts.append((m.group(1), m.group(2).upper()))  # "2010-1 QPC" → number "2010-1", nature "QPC"
        for num, nat in attempts:
            if hits := self._by_number(num, nat):
                return hits
        return []

    def _by_number(self, number, nature):
        nature_sql, args = ("", []) if nature is None else (" AND nature = ?", [nature])
        rows = self._db.execute(
            f"SELECT {_HIT_COLS} FROM decisions WHERE numero = ?{nature_sql} ORDER BY date_dec DESC, id",
            [number, *args],
        ).fetchall()
        if not rows:
            rows = self._db.execute(
                f"SELECT {_HIT_COLS} FROM decisions"
                f"  WHERE ((numero >= ? AND numero < ?) OR (numero >= ? AND numero < ?)){nature_sql}"
                "  ORDER BY date_dec DESC, id",
                [number + " ", number + "!", number + "/", number + "0", *args],
            ).fetchall()
        return [DecisionHit(*r, "") for r in rows]

    def recent(self, nature=None, limit=20, offset=0):
        """Decisions, most recent first, optionally of one nature (DC, QPC…)."""
        nature_sql, args = ("", []) if nature is None else (" WHERE nature = ?", [nature])
        rows = self._db.execute(
            f"SELECT {_HIT_COLS} FROM decisions{nature_sql} ORDER BY date_dec DESC LIMIT ? OFFSET ?",
            [*args, *page(limit, offset)],
        )
        return [DecisionHit(*r, "") for r in rows]

    def natures(self):
        """(nature, number of decisions), most frequent first."""
        return self._db.execute(
            "SELECT nature, count(*) FROM decisions GROUP BY nature ORDER BY count(*) DESC, nature").fetchall()

    # Full-text search

    def search(self, query, nature=None, limit=20, offset=0):
        """Decisions whose title or text matches all terms of `query`, best first."""
        if self._fts is None:
            raise SearchUnavailable(self._fts_error)
        sql = ("SELECT id, nature, numero, date_dec, titre, solution,"
               " snippet(decisions_fts, 1, '**', '**', '…', 24) FROM decisions_fts WHERE decisions_fts MATCH ?")
        args = [fts_query(query)]
        if nature is not None:
            sql += " AND nature = ?"
            args.append(nature)
        sql += " ORDER BY rank LIMIT ? OFFSET ?"
        return [DecisionHit(id_, nat, num, date, title or None, sol, excerpt)
                for id_, nat, num, date, title, sol, excerpt in self._fts.execute(sql, [*args, *page(limit, offset)])]
