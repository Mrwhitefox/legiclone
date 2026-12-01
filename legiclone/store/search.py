"""Filters and sort orders shared by the full-text searches of every fonds (ADR 0012).

A filter is a `(sql, args)` condition appended to `… WHERE <fts> MATCH ?`; the columns are UNINDEXED columns
of the FTS5 tables, so a filter narrows the matches without changing their ranking.
"""

import re
from datetime import date as Date

VALIDITIES = ("in_force", "repealed", "all")  # LEGI: versions in force at a date, ended for good, every version
SORTS = ("relevance", "date_desc", "date_asc")

# States of a version that ended for good (LEGI): its text or article is no longer in force. `MODIFIE` is left out:
# a modified version was replaced by a newer one, its text or article lives on.
ENDED_STATES = ("ABROGE", "ABROGE_DIFF", "ANNULE", "PERIME", "TRANSFERE", "DISJOINT", "SUBSTITUE")

_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def check_date(value, name="date"):
    """`value` (`date`, `AAAA-MM-JJ` or None) as `AAAA-MM-JJ` or None; ValueError if it is not a valid date."""
    if value in (None, ""):
        return None
    if isinstance(value, Date):
        return value.isoformat()
    if isinstance(value, str) and _DATE_RE.fullmatch(value):
        try:
            return Date.fromisoformat(value).isoformat()
        except ValueError:
            pass
    raise ValueError(f"{name.capitalize()} invalide : {value!r} (format attendu : AAAA-MM-JJ).")


def equal(column, value):
    """`column = value`, unless `value` is None or empty."""
    return [] if value in (None, "") else [(f"{column} = ?", [value])]


def between(column, date_from=None, date_to=None):
    """`column` between `date_from` and `date_to` (both included, each optional)."""
    conditions = []
    if (start := check_date(date_from, "date de début")) is not None:
        conditions.append((f"{column} >= ?", [start]))
    if (end := check_date(date_to, "date de fin")) is not None:
        conditions.append((f"{column} <= ?", [end]))
    return conditions


def order_by(sort, date_column):
    """`ORDER BY` clause of a search: relevance (FTS5 rank) or `date_column`, unknown dates last."""
    sort = sort or "relevance"
    if sort not in SORTS:
        raise ValueError(f"Tri inconnu : {sort!r} (valeurs : {', '.join(SORTS)}).")
    if sort == "relevance":
        return " ORDER BY rank"
    direction = "DESC" if sort == "date_desc" else "ASC"
    return f" ORDER BY {date_column} IS NULL, {date_column} {direction}, rank"


def apply(sql, args, conditions):
    """`sql` and `args` with `conditions` appended (`AND …`)."""
    for condition, values in conditions:
        sql += f" AND {condition}"
        args = [*args, *values]
    return sql, args
