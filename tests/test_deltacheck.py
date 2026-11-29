import io
import tarfile

import pytest

from legiclone import deltacheck
from legiclone.bundle import ALL_FONDS
from tests.conftest import CONSTIT_DELTA_ARCHIVE, CONSTIT_GLOBAL_ARCHIVE, DELTA_ARCHIVE, FIXTURES

INDEX = """<html><body><pre>
<a href="../">../</a>
<a href="Freemium_legi_global_20250713-140000.tar.gz">Freemium_legi_global_20250713-140000.tar.gz</a>
<a href="LEGI_20261127-212019.tar.gz">LEGI_20261127-212019.tar.gz</a>
<a href="/OPENDATA/LEGI/LEGI_20261128-211512.tar.gz">LEGI_20261128-211512.tar.gz</a>
<a href="LEGI_20261126-210112.tar.gz">LEGI_20261126-210112.tar.gz</a>
<a href="CONSTIT_20261129-000000.tar.gz">CONSTIT_20261129-000000.tar.gz</a>
</pre></body></html>"""


def test_latest_delta_ignores_global_and_other_fonds():
    assert deltacheck.latest_delta(INDEX, "legi") == "LEGI_20261128-211512.tar.gz"
    assert deltacheck.latest_delta(INDEX, "constit") == "CONSTIT_20261129-000000.tar.gz"
    assert deltacheck.latest_delta(INDEX, "cass") is None


@pytest.mark.parametrize("fonds", ALL_FONDS)
def test_fixture_archives(fonds):
    global_archive, deltas = deltacheck.fixture_archives(fonds)
    assert global_archive.exists() and len(deltas) == 1


def test_xml_paths_skip_html():
    paths = deltacheck.xml_paths(FIXTURES / CONSTIT_GLOBAL_ARCHIVE)
    assert "TEXTE_JURI_CONSTIT/META/META_COMMUN/ID" in paths
    assert not any(p.rsplit("/", 1)[-1].split("@")[0].islower() for p in paths)


@pytest.mark.parametrize("fonds, delta", [("constit", CONSTIT_DELTA_ARCHIVE), ("legi", DELTA_ARCHIVE)])
def test_check_fixture_delta(fonds, delta):
    assert deltacheck.check_delta(fonds, FIXTURES / delta) == ([], set())


def _add(tar, name, data):
    info = tarfile.TarInfo(name)
    info.size = len(data)
    tar.addfile(info, io.BytesIO(data))


def test_check_reports_unknown_element(tmp_path):
    # The fixture delta, with a new element in each of its documents.
    delta = tmp_path / "CONSTIT_20261201-000000.tar.gz"
    with tarfile.open(FIXTURES / CONSTIT_DELTA_ARCHIVE) as src, tarfile.open(delta, "w:gz") as dst:
        for member in src:
            data = src.extractfile(member).read() if member.isfile() else None
            if data is not None and member.name.endswith(".xml"):
                data = data.replace(b"</META_COMMUN>", b"<NOUVEAU_CHAMP>x</NOUVEAU_CHAMP></META_COMMUN>")
                _add(dst, member.name, data)
            elif data is not None:
                _add(dst, member.name, data)
            else:
                dst.addfile(member)
    errors, unknown = deltacheck.check_delta("constit", delta)
    assert errors == []
    assert unknown == {"TEXTE_JURI_CONSTIT/META/META_COMMUN/NOUVEAU_CHAMP"}


def test_check_fails_on_broken_delta(tmp_path):
    delta = tmp_path / "CONSTIT_20261201-000000.tar.gz"
    with tarfile.open(delta, "w:gz") as tar:
        name = "20261201-000000/constit/global/CONS/TEXT/00/00/CONSTEXT000099999999.xml"
        _add(tar, name, b"<TEXTE_JURI_CONSTIT><META>")
    errors, _ = deltacheck.check_delta("constit", delta)
    assert errors


def test_cli_check_reports_missing_delta(tmp_path, capsys):
    assert deltacheck.main(["check", str(tmp_path), "--fonds", "constit"]) == 1
    assert "Aucun delta CONSTIT" in capsys.readouterr().out
