import shutil
import sqlite3
from pathlib import Path

import pytest

from legiclone.importers.legi import import_legi

FIXTURES = Path(__file__).parent / "fixtures"
GLOBAL_ARCHIVE = "legi_global_20261108-140000.tar.gz"
DELTA_ARCHIVE = "LEGI_20261116-104909.tar.gz"


@pytest.fixture(scope="session")
def legi_tarballs(tmp_path_factory):
    """A tarballs directory with the sample global archive and the delta, as in `data/tarballs`."""
    d = tmp_path_factory.mktemp("tarballs")
    for name in (GLOBAL_ARCHIVE, DELTA_ARCHIVE):
        shutil.copy(FIXTURES / name, d / name)
    return d


@pytest.fixture(scope="session")
def legi_import(legi_tarballs, tmp_path_factory):
    """Full LEGI import of the fixtures. Returns (db_path, fts_path, corpus)."""
    d = tmp_path_factory.mktemp("legi")
    db_path, fts_path = d / "legi.sqlite", d / "legi-fts.sqlite"
    corpus = import_legi(db_path, legi_tarballs, fts_path, quiet=True)
    return db_path, fts_path, corpus


@pytest.fixture
def legi_db(legi_import):
    conn = sqlite3.connect(f"file:{legi_import[0]}?mode=ro", uri=True)
    yield conn
    conn.close()


@pytest.fixture
def fts_db(legi_import):
    conn = sqlite3.connect(f"file:{legi_import[1]}?mode=ro", uri=True)
    yield conn
    conn.close()


@pytest.fixture(scope="session")
def make_app(legi_import):
    """`make_app(fts=True, host=…)`: a new app over a new Library of the imported fixtures.

    A new Library each time: the app closes it when it shuts down.
    """
    from legiclone.api import create_app
    from legiclone.store import Library

    def make(fts=True, **kwargs):
        if fts:
            library = Library.from_dir(legi_import[0].parent)
        else:
            library = Library.from_paths({"legi": (legi_import[0], None)})
        return create_app(library, **kwargs)
    return make


@pytest.fixture
def legi_store(legi_import):
    from legiclone.store.legi import LegiStore

    with LegiStore(legi_import[0], legi_import[1]) as store:
        yield store


CONSTIT_GLOBAL_ARCHIVE = "constit_global_20261108-140000.tar.gz"
CONSTIT_DELTA_ARCHIVE = "CONSTIT_20261123-213608.tar.gz"


@pytest.fixture(scope="session")
def constit_import(tmp_path_factory):
    """CONSTIT import of the fixtures (global archive + delta). Returns (db_path, fts_path, corpus)."""
    from legiclone.importers.constit import import_constit

    tarballs = tmp_path_factory.mktemp("constit_tarballs")
    for name in (CONSTIT_GLOBAL_ARCHIVE, CONSTIT_DELTA_ARCHIVE):
        shutil.copy(FIXTURES / name, tarballs / name)
    d = tmp_path_factory.mktemp("constit")
    db_path, fts_path = d / "constit.sqlite", d / "constit-fts.sqlite"
    return db_path, fts_path, import_constit(db_path, tarballs, fts_path)


@pytest.fixture
def constit_db(constit_import):
    conn = sqlite3.connect(f"file:{constit_import[0]}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


CASS_GLOBAL_ARCHIVE = "cass_global_20261108-140000.tar.gz"
CASS_DELTA_ARCHIVE = "CASS_20261125-221117.tar.gz"


@pytest.fixture(scope="session")
def cass_import(tmp_path_factory):
    """CASS import of the fixtures (global archive + delta). Returns (db_path, fts_path, corpus)."""
    from legiclone.importers.cass import import_cass

    tarballs = tmp_path_factory.mktemp("cass_tarballs")
    for name in (CASS_GLOBAL_ARCHIVE, CASS_DELTA_ARCHIVE):
        shutil.copy(FIXTURES / name, tarballs / name)
    d = tmp_path_factory.mktemp("cass")
    db_path, fts_path = d / "cass.sqlite", d / "cass-fts.sqlite"
    return db_path, fts_path, import_cass(db_path, tarballs, fts_path)


@pytest.fixture
def cass_db(cass_import):
    conn = sqlite3.connect(f"file:{cass_import[0]}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


JADE_GLOBAL_ARCHIVE = "jade_global_20261108-140000.tar.gz"
JADE_DELTA_ARCHIVE = "JADE_20261128-212330.tar.gz"


@pytest.fixture(scope="session")
def jade_import(tmp_path_factory):
    """JADE import of the fixtures (global archive + delta). Returns (db_path, fts_path, corpus)."""
    from legiclone.importers.jade import import_jade

    tarballs = tmp_path_factory.mktemp("jade_tarballs")
    for name in (JADE_GLOBAL_ARCHIVE, JADE_DELTA_ARCHIVE):
        shutil.copy(FIXTURES / name, tarballs / name)
    d = tmp_path_factory.mktemp("jade")
    db_path, fts_path = d / "jade.sqlite", d / "jade-fts.sqlite"
    return db_path, fts_path, import_jade(db_path, tarballs, fts_path)


@pytest.fixture
def jade_db(jade_import):
    conn = sqlite3.connect(f"file:{jade_import[0]}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


JORF_GLOBAL_ARCHIVE = "jorf_global_20261108-140000.tar.gz"
JORF_DELTA_ARCHIVE = "JORF_20261129-002258.tar.gz"


@pytest.fixture(scope="session")
def jorf_import(tmp_path_factory):
    """JORF import of the fixtures (global archive + delta). Returns (db_path, fts_path, corpus)."""
    from legiclone.importers.jorf import import_jorf

    tarballs = tmp_path_factory.mktemp("jorf_tarballs")
    for name in (JORF_GLOBAL_ARCHIVE, JORF_DELTA_ARCHIVE):
        shutil.copy(FIXTURES / name, tarballs / name)
    d = tmp_path_factory.mktemp("jorf")
    db_path, fts_path = d / "jorf.sqlite", d / "jorf-fts.sqlite"
    return db_path, fts_path, import_jorf(db_path, tarballs, fts_path)


@pytest.fixture
def jorf_db(jorf_import):
    conn = sqlite3.connect(f"file:{jorf_import[0]}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


@pytest.fixture(scope="session")
def make_full_app(legi_import, constit_import, cass_import, jade_import, jorf_import):
    """`make_full_app(legi=True, cass=False, jade=False, jorf=False, **kwargs)`: an app over LEGI, CONSTIT,
    and CASS, JADE, JORF if asked."""
    from legiclone.api import create_app
    from legiclone.store import Library

    def make(legi=True, constit_fts=True, cass=False, jade=False, jorf=False, **kwargs):
        paths = {"constit": (constit_import[0], constit_import[1] if constit_fts else None)}
        if legi:
            paths = {"legi": (legi_import[0], legi_import[1]), **paths}
        if cass:
            paths["cass"] = (cass_import[0], cass_import[1])
        if jade:
            paths["jade"] = (jade_import[0], jade_import[1])
        if jorf:
            paths["jorf"] = (jorf_import[0], jorf_import[1])
        return create_app(Library.from_paths(paths), **kwargs)
    return make
