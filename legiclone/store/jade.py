"""Read-only access to the JADE corpus: the only module that reads `jade.sqlite` (ADR 0004, 0005).

Decisions of the administrative courts (Conseil d'État, cours administratives d'appel, tribunaux administratifs)
and of the Tribunal des conflits: a decision date (sometimes unknown), neither state nor validity dates.
JADE has no nature: the `nature` filter of the common interface selects the degree (CE, CAA, TA, TC).
A decision is found by its application number(s) (`requetes`), its ECLI or its raw NUMERO.
"""

from legiclone.importers.jade import FTS_SCHEMA_VERSION, JADE_INDEXES, JadeImportError, read_corpus
from legiclone.models import Decision, DecisionHit, Document
from legiclone.store.decisions import DecisionStore, page
from legiclone.store.legi import SearchUnavailable, fts_query
from legiclone.text import html_to_text

_HIT_COLS = "id, degre, numero, date_dec, titre, solution"


def normalize_application_number(number):
    """Application number as stored: no space, upper case (`26nt 02677` → `26NT02677`)."""
    return "".join((number or "").split()).upper()


class JadeStore(DecisionStore):
    """Read-only JADE corpus: `jade.sqlite` and, for search, `jade-fts.sqlite`."""

    titled = True  # the DILA title names the court, date and application number
    read_corpus = staticmethod(read_corpus)
    indexes = JADE_INDEXES
    fts_schema_version = FTS_SCHEMA_VERSION
    import_error = JadeImportError
    number_hint = "requête 519471, 26NT02677, ECLI…"
    nature_label = "Degré"
    case_label = "requête"

    # Common model (ADR 0005)

    def document(self, document_id):
        """Summary of a decision (CETATEXT…), or None."""
        row = self._db.execute("SELECT id, titre, date_dec FROM decisions WHERE id = ?", (document_id,)).fetchone()
        if row is None:
            return None
        id_, title, date = row
        return Document(self.corpus.fonds, id_, "decision", title, None, date, self.corpus.corpus_date)

    # Decisions

    def decision(self, decision_id):
        """The decision `decision_id` (CETATEXT…), or None."""
        row = self._db.execute(
            "SELECT id, juridiction, degre, numero, date_dec, titre, solution, ecli, contenu, formation, type_rec,"
            " publie, publi_recueil, president, rapporteur, commissaire_gvt, avocats, citation_jp"
            " FROM decisions WHERE id = ?",
            (decision_id,),
        ).fetchone()
        if row is None:
            return None
        (id_, court, degree, number, date, title, solution, ecli, contenu, formation, appeal_type,
         published, recueil, president, rapporteur, public_rapporteur, lawyers, citation_jp) = row
        case_numbers = tuple(r[0] for r in self._db.execute(
            "SELECT numero FROM requetes WHERE decision_id = ? ORDER BY numero", (id_,)))
        summary = "\n\n".join(r[0] for r in self._db.execute(
            "SELECT texte FROM sommaires WHERE decision_id = ? ORDER BY rang", (id_,)))
        cited_texts = tuple(r[0] for r in self._db.execute(
            "SELECT texte FROM liens WHERE decision_id = ? AND typelien = 'CITATION' AND texte IS NOT NULL"
            " ORDER BY rang", (id_,)))
        return Decision(
            id_, court, None, None, number, date, title, solution, ecli, html_to_text(contenu),
            formation=formation, case_numbers=case_numbers, summary=summary, president=president,
            lawyers=lawyers, rapporteur=rapporteur, cited_case_law=html_to_text(citation_jp),
            cited_texts=cited_texts, degree=degree, appeal_type=appeal_type, published=bool(published),
            recueil=recueil, public_rapporteur=public_rapporteur,
        )

    def decisions_by_number(self, number, nature=None):
        """Decisions with application number `number`, ECLI or raw NUMERO, most recent first.

        An application number is not unique: several decisions may share it. `nature` is a degree (CE, CAA…).
        """
        number = " ".join((number or "").split())
        if not number:
            raise ValueError("Numéro de décision vide.")
        degree_sql, args = ("", []) if nature is None else (" AND degre = ?", [nature.upper()])
        if number.upper().startswith("ECLI:"):
            where, key = "ecli = ?", number.upper()
        else:
            key = normalize_application_number(number)
            where = "id IN (SELECT decision_id FROM requetes WHERE numero = ?)"
            if not self._db.execute("SELECT 1 FROM requetes WHERE numero = ? LIMIT 1", (key,)).fetchone():
                where, key = "numero = ?", number  # raw NUMERO, e.g. "63099 ! 58711"
        rows = self._db.execute(
            f"SELECT {_HIT_COLS} FROM decisions WHERE {where}{degree_sql} ORDER BY date_dec DESC, id", [key, *args]
        ).fetchall()
        return self._hits(rows)

    def recent(self, nature=None, limit=20, offset=0):
        """Decisions, most recent first (unknown dates last), optionally of one degree (CE, CAA, TA, TC)."""
        degree_sql, args = ("", []) if nature is None else (" WHERE degre = ?", [nature.upper()])
        rows = self._db.execute(
            f"SELECT {_HIT_COLS} FROM decisions{degree_sql} ORDER BY date_dec DESC, id DESC LIMIT ? OFFSET ?",
            [*args, *page(limit, offset)],
        ).fetchall()
        return self._hits(rows)

    def natures(self):
        """(degree, number of decisions), most frequent first; unrecognised courts are left out."""
        return self._db.execute(
            "SELECT degre, count(*) FROM decisions WHERE degre IS NOT NULL"
            " GROUP BY degre ORDER BY count(*) DESC, degre").fetchall()

    # Full-text search

    def search(self, query, nature=None, limit=20, offset=0):
        """Decisions whose title, headnotes or text match all terms of `query`, best first."""
        if self._fts is None:
            raise SearchUnavailable(self._fts_error)
        sql = ("SELECT id, degre, numero, date_dec, titre, solution,"
               " snippet(decisions_fts, -1, '**', '**', '…', 24) FROM decisions_fts WHERE decisions_fts MATCH ?")
        args = [fts_query(query)]
        if nature is not None:
            sql += " AND degre = ?"
            args.append(nature.upper())
        sql += " ORDER BY rank LIMIT ? OFFSET ?"
        return self._hits(self._fts.execute(sql, [*args, *page(limit, offset)]).fetchall())

    def _hits(self, rows):
        """DecisionHits of `(id, degre, numero, date, title, solution[, excerpt])` rows, numbered by applications."""
        ids = [r[0] for r in rows]
        numbers = {}
        if ids:
            numbers = dict(self._db.execute(
                "SELECT decision_id, group_concat(numero, ', ') FROM"
                f" (SELECT decision_id, numero FROM requetes WHERE decision_id IN ({', '.join('?' for _ in ids)})"
                "  ORDER BY decision_id, numero) GROUP BY decision_id", ids))
        return [DecisionHit(id_, degree or None, numbers.get(id_) or numero, date or None, title or None,
                            solution or None, excerpt[0] if excerpt else "")
                for id_, degree, numero, date, title, solution, *excerpt in rows]
