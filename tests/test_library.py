"""Library of fonds (ADR 0005, 0008) and the common Document model."""

import pytest

from legiclone.store import Library, NoCorpus

ART_1240 = "LEGIARTI000032041571"


def test_from_dir_finds_fonds_and_index(legi_import):
    with Library.from_dir(legi_import[0].parent) as library:
        assert library.keys() == ["legi"]
        assert library.get("LEGI") is library.get("legi")
        assert library.get("jorf") is None
        assert library.get("legi").search_available
        assert [c.key for c in library.corpora()] == ["legi"]


def test_from_dir_without_index(legi_import, tmp_path):
    (tmp_path / "legi.sqlite").symlink_to(legi_import[0])
    with Library.from_dir(tmp_path) as library:
        assert not library.get("legi").search_available


def test_from_dir_empty(tmp_path):
    with pytest.raises(NoCorpus, match="legi.sqlite"):
        Library.from_dir(tmp_path)


def test_from_dir_overrides(legi_import, tmp_path):
    with Library.from_dir(tmp_path, {"legi": (legi_import[0], None)}) as library:
        assert library.get("legi").corpus.fonds == "LEGI"


def test_document(legi_store):
    doc = legi_store.document(ART_1240)
    assert (doc.fonds, doc.kind, doc.title, doc.date, doc.corpus_date) == (
        "LEGI", "article", "Code civil, article 1240", "2016-10-01", "2026-11-16")
    text = legi_store.document("LEGITEXT000006070721")
    assert (text.kind, text.nature, text.title) == ("texte", "CODE", "Code civil")
    assert legi_store.document("LEGISCTA000032021488") is None
    assert legi_store.document("LEGIARTI000000000000") is None
