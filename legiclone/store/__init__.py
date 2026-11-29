"""Read access to the imported corpora. Each module confines one storage schema (ADR 0004).

One SQLite database per fonds (ADR 0005), `<key>.sqlite` with its full-text index `<key>-fts.sqlite`.
`Library` opens the fonds found in a data directory and gives each one by its key (`legi`, `constit`…).
"""

from pathlib import Path
from typing import Protocol

from legiclone.models import CorpusInfo, Document


class Store(Protocol):
    """What every fonds store provides, whatever its schema."""

    corpus: CorpusInfo
    kind: str  # "texts" (LEGI), "published" (JORF, ADR 0009) or "decisions" (CONSTIT, CASS, JADE), ADR 0005

    @property
    def search_available(self) -> bool: ...

    def document(self, document_id: str) -> Document | None: ...

    def close(self) -> None: ...


class NoCorpus(Exception):
    """No fonds could be found in the data directory."""


def _store_classes():
    from legiclone.store.cass import CassStore
    from legiclone.store.constit import ConstitStore
    from legiclone.store.jade import JadeStore
    from legiclone.store.jorf import JorfStore
    from legiclone.store.legi import LegiStore

    return {"legi": LegiStore, "jorf": JorfStore, "constit": ConstitStore, "cass": CassStore, "jade": JadeStore}


FONDS = ("legi", "jorf", "constit", "cass", "jade")  # known fonds keys, in display order


class Library:
    """The fonds loaded, by key (`legi`…), in display order."""

    def __init__(self, stores):
        self._stores = dict(stores)

    @classmethod
    def from_paths(cls, paths):
        """Open `{key: (db_path, fts_path or None)}`."""
        classes = _store_classes()
        stores = {}
        try:
            for key, (db, fts) in paths.items():
                stores[key] = classes[key](db, fts)
        except BaseException:
            for s in stores.values():
                s.close()
            raise
        if not stores:
            raise NoCorpus("Aucun fonds à ouvrir.")
        if "jorf" in stores and "legi" in stores:
            stores["jorf"].legi = stores["legi"]  # state and validity of the consolidated versions (ADR 0009)
        return cls(stores)

    @classmethod
    def from_dir(cls, data_dir, overrides=None):
        """Open each known fonds whose `<key>.sqlite` exists in `data_dir`.

        `overrides` maps a key to explicit `(db_path, fts_path)`, opened even if absent from `data_dir`.
        """
        overrides = overrides or {}
        paths = {}
        for key in FONDS:
            if key in overrides:
                paths[key] = overrides[key]
            elif (db := Path(data_dir) / f"{key}.sqlite").exists():
                fts = Path(data_dir) / f"{key}-fts.sqlite"
                paths[key] = (db, fts if fts.exists() else None)
        if not paths:
            raise NoCorpus(f"Aucune base de fonds ({', '.join(f'{k}.sqlite' for k in FONDS)}) dans {data_dir}.")
        return cls.from_paths(paths)

    def get(self, key):
        """The store of fonds `key` (case-insensitive), or None if not loaded."""
        return self._stores.get(key.lower())

    def keys(self):
        return list(self._stores)

    def stores(self):
        return list(self._stores.values())

    def corpora(self):
        """CorpusInfo of each fonds loaded."""
        return [s.corpus for s in self._stores.values()]

    def close(self):
        for s in self._stores.values():
            s.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
