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


@pytest.fixture
def legi_store(legi_import):
    from legiclone.store.legi import LegiStore

    with LegiStore(legi_import[0], legi_import[1]) as store:
        yield store
