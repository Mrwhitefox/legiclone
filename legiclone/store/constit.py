"""Read-only access to the CONSTIT corpus: the only module that reads `constit.sqlite` (ADR 0004, 0005).

Decisions have a decision date, neither state nor validity dates. HTML becomes plain text, `_*` columns stay hidden.
"""

import re
import sqlite3

from legiclone.importers.constit import (
    CONSTIT_INDEXES, FTS_SCHEMA_VERSION, ConstitImportError, read_corpus,
)
from legiclone.models import Decision, DecisionHit, Document
from legiclone.store.legi import MAX_LIMIT, SearchUnavailable, fts_query
from legiclone.text import html_to_text

_HIT_COLS = "id, nature, numero, date_dec, titre, solution"
_NATURE_RE = re.compile(r"^(.*\S)\s+([A-Za-z][A-Za-z0-9]*)$")


class ConstitStore:
    """Read-only CONSTIT corpus: `constit.sqlite` and, for search, `constit-fts.sqlite`."""

    kind = "decisions"

    def __init__(self, db_path, fts_path=None):
        self._db = _connect_ro(db_path)
        try:
            self.corpus = read_corpus(self._db)
            indexes = {r[0] for r in self._db.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
            if missing := sorted(set(CONSTIT_INDEXES) - indexes):
                raise ConstitImportError(f"Index LegiClone manquants ({', '.join(missing)}) : relancer l'import.")
        except BaseException:
            self._db.close()
            raise
        self._fts = None
        self._fts_error = "Index plein texte absent."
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
        *fields, contenu, saisines = row
        return Decision(*fields, html_to_text(contenu), html_to_text(saisines))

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
            [*args, *_page(limit, offset)],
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
                for id_, nat, num, date, title, sol, excerpt in self._fts.execute(sql, [*args, *_page(limit, offset)])]


def _page(limit, offset):
    return max(1, min(int(limit), MAX_LIMIT)), max(0, int(offset))


def _connect_ro(path):
    # check_same_thread=False: read-only connections, shared by the threads of a web server.
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
