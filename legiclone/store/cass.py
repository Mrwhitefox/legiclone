"""Read-only access to the CASS corpus: the only module that reads `cass.sqlite` (ADR 0004, 0005).

Decisions of the Cour de cassation (published in the Bulletin) and of the Tribunal des conflits: a decision date,
neither state nor validity dates. A decision is found by its pourvoi(s) (`affaires`), its ECLI or its register number.
"""

import re

from legiclone.importers.cass import CASS_INDEXES, FTS_SCHEMA_VERSION, CassImportError, read_corpus
from legiclone.models import Decision, DecisionHit, Document, RelatedDecision
from legiclone.store.decisions import DecisionStore, page
from legiclone.store.legi import SearchUnavailable, fts_query
from legiclone.text import html_to_text

_HIT_COLS = "id, nature, numero, date_dec, titre, solution"
_CASE_NUMBER_JUNK = re.compile(r"[\s.]+")

def normalize_case_number(number):
    """Pourvoi as stored: no dot, no space, upper case (`07-21.881` → `07-21881`)."""
    return _CASE_NUMBER_JUNK.sub("", number or "").upper()

class CassStore(DecisionStore):
    """Read-only CASS corpus: `cass.sqlite` and, for search, `cass-fts.sqlite`."""

    titled = True  # the DILA title names the court, chamber, date and pourvois
    read_corpus = staticmethod(read_corpus)
    indexes = CASS_INDEXES
    fts_schema_version = FTS_SCHEMA_VERSION
    import_error = CassImportError
    number_hint = "pourvoi 07-21.881, ECLI…"

    # Common model (ADR 0005)

    def document(self, document_id):
        """Summary of a decision (JURITEXT…), or None."""
        row = self._db.execute("SELECT id, titre, nature, date_dec FROM decisions WHERE id = ?",
                               (document_id,)).fetchone()
        if row is None:
            return None
        id_, title, nature, date = row
        return Document(self.corpus.fonds, id_, "decision", title, nature, date, self.corpus.corpus_date)

    # Decisions

    def decision(self, decision_id):
        """The decision `decision_id` (JURITEXT…), or None."""
        row = self._db.execute(
            "SELECT id, juridiction, nature, numero, date_dec, titre, solution, ecli, contenu, formation, publi_bull,"
            " form_dec_att, date_dec_att, president, avocat_gl, avocats, rapporteur, citation_jp"
            " FROM decisions WHERE id = ?",
            (decision_id,),
        ).fetchone()
        if row is None:
            return None
        (id_, court, nature, number, date, title, solution, ecli, contenu, formation, bulletin,
         appealed_court, appealed_date, president, advocate_general, lawyers, rapporteur, citation_jp) = row
        case_numbers = tuple(r[0] for r in self._db.execute(
            "SELECT numero FROM affaires WHERE decision_id = ? ORDER BY numero", (id_,)))
        summary = "\n\n".join(r[0] for r in self._db.execute(
            "SELECT texte FROM sommaires WHERE decision_id = ? ORDER BY rang", (id_,)))
        cited_texts = tuple(r[0] for r in self._db.execute(
            "SELECT texte FROM liens WHERE decision_id = ? AND typelien = 'CITATION' AND texte IS NOT NULL"
            " ORDER BY rang", (id_,)))
        return Decision(
            id_, court, nature, None, number, date, title, solution, ecli, html_to_text(contenu),
            formation=formation, case_numbers=case_numbers, summary=summary, bulletin=bulletin,
            appealed_court=appealed_court, appealed_date=appealed_date, president=president,
            advocate_general=advocate_general, lawyers=lawyers, rapporteur=rapporteur,
            cited_case_law=html_to_text(citation_jp), cited_texts=cited_texts, related=self._related(id_),
        )

    def _related(self, decision_id):
        """Procedural history: decisions this one points to, then decisions of the fonds pointing to it."""
        out = []
        for cible, date, text in self._db.execute(
                "SELECT cible_id, date, texte FROM liens WHERE decision_id = ? AND typelien = 'SUITE_PROCEDURALE'"
                " AND cible_id IS NOT NULL ORDER BY rang", (decision_id,)).fetchall():
            known = self._db.execute("SELECT date_dec, titre FROM decisions WHERE id = ?", (cible,)).fetchone()
            out.append(RelatedDecision("source", cible, *(known or (date, text)), known is not None))
        out += [
            RelatedDecision("cible", id_, date, title, True)
            for id_, date, title in self._db.execute(
                "SELECT DISTINCT d.id, d.date_dec, d.titre FROM liens l JOIN decisions d ON d.id = l.decision_id"
                " WHERE l.cible_id = ? AND l.typelien = 'SUITE_PROCEDURALE' ORDER BY d.date_dec, d.id",
                (decision_id,))
        ]
        return tuple(out)

    def decisions_by_number(self, number, nature=None):
        """Decisions with pourvoi `number` (`07-21.881` or `07-21881`), ECLI or register number, most recent first.

        A pourvoi is not unique: several decisions may share it (the same case judged twice).
        """
        number = " ".join((number or "").split())
        if not number:
            raise ValueError("Numéro de décision vide.")
        nature_sql, args = ("", []) if nature is None else (" AND nature = ?", [nature])
        if number.upper().startswith("ECLI:"):
            where, key = "ecli = ?", number.upper()
        else:
            key = normalize_case_number(number)
            where = "id IN (SELECT decision_id FROM affaires WHERE numero = ?)"
            if not self._db.execute("SELECT 1 FROM affaires WHERE numero = ? LIMIT 1", (key,)).fetchone():
                where = "numero = ?"  # register number, e.g. P2000653
        rows = self._db.execute(
            f"SELECT {_HIT_COLS} FROM decisions WHERE {where}{nature_sql} ORDER BY date_dec DESC, id", [key, *args]
        ).fetchall()
        return self._hits(rows)

    def recent(self, nature=None, limit=20, offset=0):
        """Decisions, most recent first, optionally of one nature (ARRET, AVIS…)."""
        nature_sql, args = ("", []) if nature is None else (" WHERE nature = ?", [nature])
        rows = self._db.execute(
            f"SELECT {_HIT_COLS} FROM decisions{nature_sql} ORDER BY date_dec DESC, id DESC LIMIT ? OFFSET ?",
            [*args, *page(limit, offset)],
        ).fetchall()
        return self._hits(rows)

    def natures(self):
        """(nature, number of decisions), most frequent first; decisions without nature are left out."""
        return self._db.execute(
            "SELECT nature, count(*) FROM decisions WHERE nature IS NOT NULL"
            " GROUP BY nature ORDER BY count(*) DESC, nature").fetchall()

    # Full-text search

    def search(self, query, nature=None, limit=20, offset=0):
        """Decisions whose title, headnotes or text match all terms of `query`, best first."""
        if self._fts is None:
            raise SearchUnavailable(self._fts_error)
        sql = ("SELECT id, nature, numero, date_dec, titre, solution,"
               " snippet(decisions_fts, -1, '**', '**', '…', 24) FROM decisions_fts WHERE decisions_fts MATCH ?")
        args = [fts_query(query)]
        if nature is not None:
            sql += " AND nature = ?"
            args.append(nature)
        sql += " ORDER BY rank LIMIT ? OFFSET ?"
        return self._hits(self._fts.execute(sql, [*args, *page(limit, offset)]).fetchall())

    def _hits(self, rows):
        """DecisionHits of `(id, nature, numero, date, title, solution[, excerpt])` rows, numbered by pourvois."""
        ids = [r[0] for r in rows]
        numbers = {}
        if ids:
            numbers = dict(self._db.execute(
                "SELECT decision_id, group_concat(numero, ', ') FROM"
                f" (SELECT decision_id, numero FROM affaires WHERE decision_id IN ({', '.join('?' for _ in ids)})"
                "  ORDER BY decision_id, numero) GROUP BY decision_id", ids))
        return [DecisionHit(id_, nature or None, numbers.get(id_) or numero, date, title or None, solution or None,
                            excerpt[0] if excerpt else "")
                for id_, nature, numero, date, title, solution, *excerpt in rows]
