"""Identifiers typed in the search bar (ADR 0010): `resolve` gives the page of the document, or None."""

import pytest

from legiclone.resolve import object_href, resolve
from legiclone.store import Library


@pytest.fixture(scope="module")
def library(legi_import, constit_import, cass_import, jade_import, jorf_import):
    with Library.from_paths({key: imp[:2] for key, imp in (
            ("legi", legi_import), ("jorf", jorf_import), ("constit", constit_import), ("cass", cass_import),
            ("jade", jade_import))}) as lib:
        yield lib


@pytest.mark.parametrize("text, url", [
    # DILA identifiers, case and surrounding spaces ignored
    ("LEGIARTI000032041571", "/legi/articles/LEGIARTI000032041571"),
    ("  legitext000006070721 ", "/legi/textes/LEGITEXT000006070721"),
    ("LEGITEXT000006068346", "/legi/textes/JORFTEXT000000874448?date=2003-08-02"),  # not in force today
    ("LEGISCTA000032021488", "/legi/textes/LEGITEXT000006070721?section=LEGISCTA000032021488"),
    ("JORFTEXT000055160377", "/jorf/textes/JORFTEXT000055160377"),
    ("JORFTEXT000055088405", "/legi/textes/JORFTEXT000055088405"),  # not in JORF: cid of a LEGI text
    ("JORFARTI000048424522", "/jorf/articles/JORFARTI000048424522"),
    ("JORFCONT000055160035", "/jorf/jo/JORFCONT000055160035"),
    ("JURITEXT000019025171", "/cass/decisions/JURITEXT000019025171"),
    ("CETATEXT000025402136", "/jade/decisions/CETATEXT000025402136"),
    ("CONSTEXT000017665605", "/constit/decisions/CONSTEXT000017665605"),
    # NOR
    ("rcar2631668s", "/jorf/textes/JORFTEXT000055160377"),
    # Decision numbers designating exactly one decision
    ("08-13.643", "/cass/decisions/JURITEXT000021472282"),
    ("08-13643", "/cass/decisions/JURITEXT000021472282"),
    ("ecli:fr:ccass:2020:ap00653", "/cass/decisions/JURITEXT000042128145"),
    ("ECLI:FR:CESSR:2012:333713.20120222", "/jade/decisions/CETATEXT000025402136"),
    ("333713", "/jade/decisions/CETATEXT000025402136"),
    ("2010-1 QPC", "/constit/decisions/CONSTEXT000022480064"),
    ("71-44  dc", "/constit/decisions/CONSTEXT000017665605"),
])
def test_resolved(library, text, url):
    assert resolve(library, text) == url


@pytest.mark.parametrize("text", [
    "", "   ", None,
    "responsabilité", "dommage autrui", "code civil",  # words
    "1240", "82263", "2026",  # bare numbers: searched, never resolved
    "2010-1", "71-44",  # CONSTIT number without nature
    "LEGIARTI000000000000", "JORFTEXT000000000001", "CONSTEXT000000000000", "JURITEXT000000000000",  # unknown
    "LEGIARTI00003204157",  # 11 digits
    "XXXX0000000X",  # NOR of no text
    "18-18.542", "01PA03752",  # pourvoi / application number shared by two decisions
    "99-99.999", "999999", "ECLI:FR:CC:1900:1",  # numbers of no decision
])
def test_not_resolved(library, text):
    assert resolve(library, text) is None


def test_fonds_not_loaded(legi_import, constit_import):
    with Library.from_paths({"legi": legi_import[:2], "constit": constit_import[:2]}) as lib:
        assert resolve(lib, "JORFTEXT000055160377") is None  # JORF not loaded
        assert resolve(lib, "JURITEXT000019025171") is None and resolve(lib, "08-13.643") is None  # CASS neither
        assert resolve(lib, "rcar2631668s") is None
        assert resolve(lib, "JORFTEXT000055088405") == "/legi/textes/JORFTEXT000055088405"
        assert resolve(lib, "2010-1 QPC") == "/constit/decisions/CONSTEXT000022480064"
    with Library.from_paths({"constit": constit_import[:2]}) as lib:
        assert resolve(lib, "LEGIARTI000032041571") is None


def test_object_href(library):
    assert object_href(library, None) is None and object_href(library, "") is None
    assert object_href(library, "JORFSCTA000055160392") is None  # no page of its own
