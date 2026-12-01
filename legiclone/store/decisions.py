"""What the stores of decisions (CONSTIT, CASS, JADE) and of published texts (JORF) share:
opening, checks and full-text index (ADR 0005, 0006).

A subclass sets `read_corpus`, `indexes`, `fts_schema_version` and `import_error`, and adds its queries.
"""

import sqlite3

from legiclone.models import DecisionFilters
from legiclone.store.legi import MAX_LIMIT, SEARCH_COUNT_CAP, SearchUnavailable, count_capped, fts_query
from legiclone.store.search import apply, between, equal, order_by

_DECISION_DATE = "NULLIF(date_dec, '2999-01-01')"  # date of a decision, in searches (unknown: NULL)

NATURE_HELP = ("Nature DILA : DC, QPC, AN… (CONSTIT) ; ARRET, AVIS, ORDONNANCE… (CASS) ;"
               " degré CE, CAA, TA, TC (JADE).")


class BaseStore:
    """Read-only corpus of a fonds with its own schema: `<fonds>.sqlite` and, for search, `<fonds>-fts.sqlite`."""

    kind = None
    read_corpus = None  # function(conn) -> CorpusInfo, raising `import_error`
    indexes = ()
    fts_schema_version = None
    import_error = Exception

    def __init__(self, db_path, fts_path=None):
        self._db = connect_ro(db_path)
        try:
            self.corpus = type(self).read_corpus(self._db)
            existing = {r[0] for r in self._db.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
            if missing := sorted(set(self.indexes) - existing):
                raise self.import_error(f"Index LegiClone manquants ({', '.join(missing)}) : relancer l'import.")
        except BaseException:
            self._db.close()
            raise
        self._fts = None
        self._fts_error = "Index plein texte absent."
        self._document_count = None
        if fts_path is not None:
            self._open_fts(fts_path)

    def _open_fts(self, fts_path):
        try:
            fts = connect_ro(fts_path)
            meta = dict(fts.execute("SELECT key, value FROM meta"))
        except sqlite3.Error as e:
            self._fts_error = f"Index plein texte illisible : {e}"
            return
        if meta.get("fts_schema_version") != str(self.fts_schema_version):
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

    document_table = None  # main table of the fonds, counted by `document_count`
    document_label = None  # what `document_count` counts, in the web pages

    def document_count(self):
        """Number of main documents of the fonds (rows of `document_table`); computed once."""
        if self._document_count is None:
            self._document_count = self._db.execute(f"SELECT count(*) FROM {self.document_table}").fetchone()[0]
        return self._document_count

    def _match(self, sql, query, conditions):
        """`sql` (ending with `MATCH ?`) and its arguments, with the `conditions` of a search (`store.search`)."""
        if self._fts is None:
            raise SearchUnavailable(self._fts_error)
        return apply(sql, [fts_query(query)], conditions)

    def close(self):
        self._db.close()
        if self._fts is not None:
            self._fts.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class DecisionStore(BaseStore):
    """Read-only decisions corpus (CONSTIT, CASS, JADE)."""

    kind = "decisions"
    titled = False  # True: web pages head a decision with its DILA title rather than its number
    number_hint = ""  # example numbers, shown in the web forms
    nature_label = "Nature"  # label of the `nature` filter in the web forms (JADE: degree)
    case_label = "pourvoi"  # what `case_numbers` are, in the web pages
    document_table = "decisions"
    document_label = "décisions"
    nature_column = "nature"  # column of `decisions_fts` filtered by `nature` (JADE: degre)

    def _nature_value(self, nature):
        """`nature` as stored in `nature_column`."""
        return nature

    court_column = "juridiction"  # column of `decisions_fts` filtered by `court` (None: no such filter)
    formation_column = "formation"  # column of `decisions_fts` filtered by `formation` (None: no such filter)

    def _match_decisions(self, select, query, nature, date_from=None, date_to=None, court=None, formation=None):
        """`SELECT <select> FROM decisions_fts WHERE … MATCH ?` with the filters of a search, and its arguments.

        `date_from`/`date_to`: date of the decision ; `court`, `formation`: as `facets` lists them (ADR 0012).
        """
        for name, value, column in (("juridiction", court, self.court_column),
                                    ("formation", formation, self.formation_column)):
            if value and column is None:
                raise ValueError(f"Filtre « {name} » sans objet pour le fonds {self.corpus.fonds}.")
        conditions = [*equal(self.nature_column, None if nature is None else self._nature_value(nature)),
                      *between(_DECISION_DATE, date_from, date_to)]
        if self.court_column:
            conditions += equal(self.court_column, court)
        if self.formation_column:
            conditions += equal(self.formation_column, formation)
        return self._match(f"SELECT {select} FROM decisions_fts WHERE decisions_fts MATCH ?", query, conditions)

    def _search_decisions(self, select, query, nature, limit, offset, sort=None, **filters):
        """Rows of `select` for the decisions matching `query` and the filters, by relevance or date (`sort`)."""
        sql, args = self._match_decisions(select, query, nature, **filters)
        sql += order_by(sort, _DECISION_DATE) + " LIMIT ? OFFSET ?"
        return self._fts.execute(sql, [*args, *page(limit, offset)]).fetchall()

    def search_count(self, query, nature=None, cap=SEARCH_COUNT_CAP, *, date_from=None, date_to=None, court=None,
                     formation=None):
        """Number of decisions `search` would find, at most `cap + 1` (beyond: "cap+")."""
        return count_capped(self._fts, *self._match_decisions("1", query, nature, date_from, date_to, court,
                                                               formation), cap)

    def filter_values(self):
        """`DecisionFilters`: the values of the `nature`, `court` and `formation` filters of `search`."""
        facets = self.facets()
        return DecisionFilters(tuple(n for n, _ in self.natures() if n), tuple(facets["court"]),
                               tuple(facets["formation"]))

    def facets(self):
        """{"court": [...], "formation": [...]}: values of the court and formation filters, sorted; computed once."""
        if getattr(self, "_facets", None) is None:
            self._facets = {}
            for key, column in (("court", self.court_column), ("formation", self.formation_column)):
                self._facets[key] = [] if column is None else [r[0] for r in self._db.execute(
                    f"SELECT DISTINCT {column} FROM decisions WHERE {column} IS NOT NULL AND {column} != ''"
                    f" ORDER BY {column}")]
        return self._facets

def page(limit, offset):
    """(limit, offset) clamped to what a request may ask."""
    return max(1, min(int(limit), MAX_LIMIT)), max(0, int(offset))


def connect_ro(path):
    # check_same_thread=False: read-only connections, shared by the threads of a web server.
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
