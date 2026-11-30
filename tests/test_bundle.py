import dataclasses
import hashlib
import json
import shutil
import tomllib
from pathlib import Path

import pytest

import legiclone
from legiclone import bundle as bundle_module
from legiclone.__main__ import main
from legiclone.bundle import (
    MANIFEST, NAMESPACE, SIG, SIGNER_IDENTITY, SUMS, BundleError, build_bundle, import_bundle, select_archives,
    ssh_keygen, verify_bundle,
)
from legiclone.importers.constit import ConstitImportError
from legiclone.store.cass import CassStore
from legiclone.store.constit import ConstitStore
from legiclone.store.jade import JadeStore
from legiclone.store.jorf import JorfStore
from legiclone.store.legi import LegiStore
from tests.conftest import (
    CASS_DELTA_ARCHIVE, CASS_GLOBAL_ARCHIVE, CONSTIT_DELTA_ARCHIVE, CONSTIT_GLOBAL_ARCHIVE, DELTA_ARCHIVE, FIXTURES,
    GLOBAL_ARCHIVE, JADE_DELTA_ARCHIVE, JADE_GLOBAL_ARCHIVE, JORF_DELTA_ARCHIVE, JORF_GLOBAL_ARCHIVE,
)

ARCHIVES = {
    "legi": (GLOBAL_ARCHIVE, DELTA_ARCHIVE),
    "constit": (CONSTIT_GLOBAL_ARCHIVE, CONSTIT_DELTA_ARCHIVE),
    "cass": (CASS_GLOBAL_ARCHIVE, CASS_DELTA_ARCHIVE),
    "jade": (JADE_GLOBAL_ARCHIVE, JADE_DELTA_ARCHIVE),
    "jorf": (JORF_GLOBAL_ARCHIVE, JORF_DELTA_ARCHIVE),
}
BUNDLE_FILES = sorted([MANIFEST, *(f"{fonds}/{name}" for fonds, names in ARCHIVES.items() for name in names)])


def _keygen(path):
    assert ssh_keygen(["-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", str(path)]).returncode == 0
    return path


def _allowed_signers(path, key):
    path.write_text(f"{SIGNER_IDENTITY} {Path(f'{key}.pub').read_text()}")
    return path


@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    d = tmp_path_factory.mktemp("keys")
    key, other = _keygen(d / "sign"), _keygen(d / "other")
    return key, _allowed_signers(d / "allowed_signers", key), _allowed_signers(d / "other_signers", other), other


@pytest.fixture(scope="module")
def tarballs(tmp_path_factory):
    """LEGI, CONSTIT, CASS, JADE and JORF archives of the fixtures in one directory, as in `data/tarballs`."""
    d = tmp_path_factory.mktemp("all_tarballs")
    for names in ARCHIVES.values():
        for name in names:
            shutil.copy(FIXTURES / name, d / name)
    return d


@pytest.fixture(scope="module")
def signed_bundle(tarballs, keys, tmp_path_factory):
    return build_bundle(tarballs, tmp_path_factory.mktemp("bundles"), keys[0])


@pytest.fixture
def bundle_copy(signed_bundle, tmp_path):
    return Path(shutil.copytree(signed_bundle, tmp_path / signed_bundle.name))


def test_version_matches_pyproject():
    pyproject = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text())
    assert legiclone.__version__ == pyproject["project"]["version"]


def test_docker_default_versions_match_pyproject():
    # Without LEGICLONE_VERSION, `docker compose build` tags the image with these defaults.
    root = Path(__file__).parent.parent
    version = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
    assert f"ARG LEGICLONE_VERSION={version}\n" in (root / "Dockerfile").read_text()
    compose = (root / "compose.yaml").read_text()
    assert compose.count("${LEGICLONE_VERSION:-") == compose.count(f"${{LEGICLONE_VERSION:-{version}}}") == 2


def test_select_ignores_archives_before_latest_global(tmp_path, tarballs):
    for name in (GLOBAL_ARCHIVE, DELTA_ARCHIVE, CONSTIT_GLOBAL_ARCHIVE, CONSTIT_DELTA_ARCHIVE):
        shutil.copy(tarballs / name, tmp_path / name)
    (tmp_path / "LEGI_20261101-000000.tar.gz").write_bytes(b"")  # before the global archive
    (tmp_path / "Freemium_legi_global_20250101-000000.tar.gz").write_bytes(b"")  # older global
    (tmp_path / "CONSTIT_20261101-000000.tar.gz").write_bytes(b"")
    (tmp_path / "Freemium_constit_global_20250101-000000.tar.gz").write_bytes(b"")
    (tmp_path / "notes.txt").write_text("")
    assert select_archives(tmp_path, "legi") == (GLOBAL_ARCHIVE, [DELTA_ARCHIVE])
    assert select_archives(tmp_path, "constit") == (CONSTIT_GLOBAL_ARCHIVE, [CONSTIT_DELTA_ARCHIVE])


@pytest.mark.parametrize("fonds, delta", [("legi", DELTA_ARCHIVE), ("constit", CONSTIT_DELTA_ARCHIVE)])
def test_select_requires_global(tmp_path, fonds, delta):
    (tmp_path / delta).write_bytes(b"")
    with pytest.raises(BundleError, match=f"archive globale {fonds.upper()}"):
        select_archives(tmp_path, fonds)


def test_bundle_layout(signed_bundle):
    assert signed_bundle.name == "legiclone-bundle-20261129"  # most recent archive of all fonds
    files = sorted(p.relative_to(signed_bundle).as_posix() for p in signed_bundle.rglob("*") if p.is_file())
    assert files == sorted([SUMS, SIG, *BUNDLE_FILES])
    manifest = json.loads((signed_bundle / MANIFEST).read_text())
    assert manifest["format"] == 1
    assert manifest["legiclone_version"] == legiclone.__version__
    assert manifest["fonds"] == {
        "legi": {
            "global": GLOBAL_ARCHIVE, "deltas": [DELTA_ARCHIVE],
            "last_update": "20261116-104909", "corpus_date": "2026-11-16",
        },
        "constit": {
            "global": CONSTIT_GLOBAL_ARCHIVE, "deltas": [CONSTIT_DELTA_ARCHIVE],
            "last_update": "20261123-213608", "corpus_date": "2026-11-23",
        },
        "cass": {
            "global": CASS_GLOBAL_ARCHIVE, "deltas": [CASS_DELTA_ARCHIVE],
            "last_update": "20261125-221117", "corpus_date": "2026-11-25",
        },
        "jade": {
            "global": JADE_GLOBAL_ARCHIVE, "deltas": [JADE_DELTA_ARCHIVE],
            "last_update": "20261128-212330", "corpus_date": "2026-11-28",
        },
        "jorf": {
            "global": JORF_GLOBAL_ARCHIVE, "deltas": [JORF_DELTA_ARCHIVE],
            "last_update": "20261129-002258", "corpus_date": "2026-11-29",
        },
    }
    listed = [line.split("  ", 1)[1] for line in (signed_bundle / SUMS).read_text().splitlines()]
    assert listed == BUNDLE_FILES
    assert not list(signed_bundle.parent.glob("*.tmp"))


def test_bundle_archives_unmodified(signed_bundle, tarballs):
    for fonds, names in ARCHIVES.items():
        for name in names:
            assert (signed_bundle / fonds / name).read_bytes() == (tarballs / name).read_bytes()


def test_bundle_single_fonds(tarballs, keys, tmp_path):
    bundle = build_bundle(tarballs, tmp_path, keys[0], ["legi"])
    assert bundle.name == "legiclone-bundle-20261116"
    assert list(verify_bundle(bundle, keys[1])["fonds"]) == ["legi"]
    assert not (bundle / "constit").exists()


def test_bundle_missing_fonds(legi_tarballs, keys, tmp_path):
    with pytest.raises(BundleError, match="archive globale CONSTIT"):
        build_bundle(legi_tarballs, tmp_path, keys[0])
    assert list(tmp_path.iterdir()) == []


def test_bundle_unknown_fonds(tarballs, keys, tmp_path):
    with pytest.raises(BundleError, match="invalides"):
        build_bundle(tarballs, tmp_path, keys[0], ["legi", "inconnu"])


def test_bundle_already_exists(signed_bundle, tarballs, keys):
    with pytest.raises(BundleError, match="existe déjà"):
        build_bundle(tarballs, signed_bundle.parent, keys[0])


def test_missing_key(tarballs, tmp_path):
    with pytest.raises(BundleError, match="Clé de signature introuvable"):
        build_bundle(tarballs, tmp_path, tmp_path / "absent")
    assert list(tmp_path.iterdir()) == []


def test_verify_ok(signed_bundle, keys):
    fonds = verify_bundle(signed_bundle, keys[1])["fonds"]
    assert fonds["legi"]["last_update"] == "20261116-104909"
    assert fonds["constit"]["last_update"] == "20261123-213608"
    assert fonds["cass"]["last_update"] == "20261125-221117"
    assert fonds["jade"]["last_update"] == "20261128-212330"
    assert fonds["jorf"]["last_update"] == "20261129-002258"


def _tamper_archive(b, keys=None, path=f"legi/{DELTA_ARCHIVE}"):
    with open(b / path, "r+b") as f:
        f.seek(100)
        byte = f.read(1)
        f.seek(100)
        f.write(bytes([byte[0] ^ 1]))


def _resign(b, keys):
    (b / SIG).unlink()
    assert ssh_keygen(["-q", "-Y", "sign", "-f", str(keys[0]), "-n", NAMESPACE, str(b / SUMS)]).returncode == 0


def _edit_sums(b, keys, edit):
    (b / SUMS).write_text(edit((b / SUMS).read_text()))
    _resign(b, keys)


def _edit_manifest(b, keys, edit):
    """Manifest changed by `edit`, correctly hashed and signed."""
    manifest = json.loads((b / MANIFEST).read_text())
    edit(manifest)
    (b / MANIFEST).write_text(json.dumps(manifest))
    digest = hashlib.sha256((b / MANIFEST).read_bytes()).hexdigest()
    _edit_sums(b, keys, lambda s: "".join(
        f"{digest}  {MANIFEST}\n" if line.endswith(f"  {MANIFEST}") else f"{line}\n" for line in s.splitlines()
    ))


@pytest.mark.parametrize(
    "alter, message",
    [
        (_tamper_archive, "Empreinte SHA-256 invalide"),
        (lambda b, k: _tamper_archive(b, k, f"constit/{CONSTIT_DELTA_ARCHIVE}"), "Empreinte SHA-256 invalide"),
        (lambda b, k: _tamper_archive(b, k, f"cass/{CASS_DELTA_ARCHIVE}"), "Empreinte SHA-256 invalide"),
        (lambda b, k: _tamper_archive(b, k, f"jade/{JADE_DELTA_ARCHIVE}"), "Empreinte SHA-256 invalide"),
        (lambda b, k: _tamper_archive(b, k, f"jorf/{JORF_DELTA_ARCHIVE}"), "Empreinte SHA-256 invalide"),
        (lambda b, k: (b / "legi" / "LEGI_20261120-000000.tar.gz").write_bytes(b"x"), "non signés"),
        (lambda b, k: (b / "legi" / "lien").symlink_to(b / MANIFEST), "non signés"),
        (lambda b, k: (b / "legi" / DELTA_ARCHIVE).unlink(), "manquants"),
        (lambda b, k: shutil.rmtree(b / "constit"), "manquants"),
        (lambda b, k: (b / SIG).unlink(), "SHA256SUMS.sig absent"),
        (lambda b, k: (b / SUMS).write_text((b / SUMS).read_text() + f"{'0' * 64}  x\n"), "Signature du bundle invalide"),
        (lambda b, k: _edit_sums(b, k, lambda s: s + f"{'0' * 64}  ../x\n"), f"ligne {len(BUNDLE_FILES) + 1} invalide"),
        (lambda b, k: _edit_sums(b, k, lambda s: s + f"{'0' * 64}  /etc/passwd\n"), f"ligne {len(BUNDLE_FILES) + 1} invalide"),
        (lambda b, k: _edit_sums(b, k, lambda s: s.replace("  ", " ", 1)), "ligne 1 invalide"),
        (lambda b, k: _edit_manifest(b, k, lambda m: m["fonds"]["legi"].update(deltas=[])),
         "MANIFEST.json ne correspond pas"),
        (lambda b, k: _edit_manifest(b, k, lambda m: m["fonds"].pop("constit")), "MANIFEST.json ne correspond pas"),
        (lambda b, k: _edit_manifest(b, k, lambda m: m["fonds"].update(inconnu=m["fonds"].pop("constit"))),
         "Fonds inconnus dans MANIFEST.json : inconnu"),
        (lambda b, k: _edit_manifest(b, k, lambda m: m.update(fonds={})), "aucun fonds"),
    ],
    ids=["archive-modifiee", "archive-constit-modifiee", "archive-cass-modifiee", "archive-jade-modifiee", "archive-jorf-modifiee",
         "fichier-en-trop", "lien-symbolique", "fichier-manquant",
         "fonds-manquant", "signature-absente", "sums-modifie", "chemin-parent", "chemin-absolu", "ligne-mal-formee",
         "manifest-incoherent", "manifest-sans-constit", "fonds-inconnu", "manifest-vide"],
)
def test_verify_refuses(bundle_copy, keys, alter, message):
    alter(bundle_copy, keys)
    with pytest.raises(BundleError, match=message):
        verify_bundle(bundle_copy, keys[1])


def test_verify_refuses_other_signer(signed_bundle, keys):
    with pytest.raises(BundleError, match="Signature du bundle invalide"):
        verify_bundle(signed_bundle, keys[2])


def test_verify_refuses_other_namespace(bundle_copy, keys):
    (bundle_copy / SIG).unlink()
    assert ssh_keygen(["-q", "-Y", "sign", "-f", str(keys[0]), "-n", "file", str(bundle_copy / SUMS)]).returncode == 0
    with pytest.raises(BundleError, match="Signature du bundle invalide"):
        verify_bundle(bundle_copy, keys[1])


def test_verify_refuses_file_instead_of_directory(tmp_path, keys):
    (tmp_path / "bundle.tar").write_bytes(b"")
    with pytest.raises(BundleError, match="extraite"):
        verify_bundle(tmp_path / "bundle.tar", keys[1])


def test_import_bundle_end_to_end(signed_bundle, keys, tmp_path):
    data = tmp_path / "data"
    manifest, corpora = import_bundle(signed_bundle, keys[1], data, quiet=True)
    assert list(corpora) == ["legi", "constit", "cass", "jade", "jorf"]
    for fonds, corpus in corpora.items():
        assert corpus.last_update == manifest["fonds"][fonds]["last_update"]
    assert corpora["constit"].last_update == "20261123-213608"
    assert corpora["cass"].last_update == "20261125-221117"
    assert corpora["jade"].last_update == "20261128-212330"
    assert corpora["jorf"].last_update == "20261129-002258"
    with LegiStore(data / "legi.sqlite", data / "legi-fts.sqlite") as store:
        assert store.search_available
    with ConstitStore(data / "constit.sqlite", data / "constit-fts.sqlite") as store:
        assert store.search_available
    with CassStore(data / "cass.sqlite", data / "cass-fts.sqlite") as store:
        assert store.search_available
    with JadeStore(data / "jade.sqlite", data / "jade-fts.sqlite") as store:
        assert store.search_available
    with JorfStore(data / "jorf.sqlite", data / "jorf-fts.sqlite") as store:
        assert store.search_available
    # re-importing the same bundle changes nothing: the archives already applied are skipped
    before = {p.name: p.read_bytes() for p in data.glob("constit*.sqlite")}
    _, again = import_bundle(signed_bundle, keys[1], data, quiet=True)
    assert again == corpora
    assert {p.name: p.read_bytes() for p in data.glob("constit*.sqlite")} == before


def test_import_refused_bundle_leaves_no_database(bundle_copy, keys, tmp_path):
    _tamper_archive(bundle_copy, keys, f"constit/{CONSTIT_DELTA_ARCHIVE}")
    with pytest.raises(BundleError):
        import_bundle(bundle_copy, keys[1], tmp_path)
    assert list(tmp_path.glob("*.sqlite")) == []


def test_cli_import_failure_of_one_fonds(bundle_copy, keys, tmp_path, monkeypatch, capsys):
    def fail(*args):
        raise ConstitImportError("échec simulé")

    constit = dataclasses.replace(bundle_module.FONDS_SPECS["constit"], import_dir=fail)
    specs = {**bundle_module.FONDS_SPECS, "constit": constit}
    monkeypatch.setattr(bundle_module, "FONDS_SPECS", specs)
    assert main(["import", "bundle", str(bundle_copy), "--allowed-signers", str(keys[1]),
                 "--data-dir", str(tmp_path)]) == 1
    assert "Échec de l'import : échec simulé" in capsys.readouterr().err


def test_cli_sync_and_import(tarballs, keys, tmp_path, capsys):
    # private copy: the bundle hard-links the archives, and this test alters one of them
    tarballs = Path(shutil.copytree(tarballs, tmp_path / "tarballs"))
    out = tmp_path / "bundles"
    assert main(["sync", "--no-download", "--key", str(keys[0]), "--tarballs", str(tarballs),
                 "--out", str(out)]) == 0
    bundle = out / "legiclone-bundle-20261129"
    assert "Bundle signé" in capsys.readouterr().out
    data = tmp_path / "data"
    assert main(["import", "bundle", str(bundle), "--allowed-signers", str(keys[1]), "--data-dir", str(data)]) == 0
    printed = capsys.readouterr().out
    assert "Import LEGI terminé : corpus du 2026-11-16" in printed
    assert "Import CONSTIT terminé : corpus du 2026-11-23" in printed
    assert "Import CASS terminé : corpus du 2026-11-25" in printed
    assert "Import JADE terminé : corpus du 2026-11-28" in printed
    assert "Import JORF terminé : corpus du 2026-11-29" in printed
    _tamper_archive(bundle)
    assert main(["import", "bundle", str(bundle), "--allowed-signers", str(keys[1]), "--data-dir", str(data)]) == 1
    assert "Bundle refusé : Empreinte SHA-256 invalide" in capsys.readouterr().err


def test_cli_sync_single_fonds(legi_tarballs, keys, tmp_path, capsys):
    out = tmp_path / "bundles"
    assert main(["sync", "--no-download", "--fonds", "legi", "--key", str(keys[0]),
                 "--tarballs", str(legi_tarballs), "--out", str(out)]) == 0
    assert (out / "legiclone-bundle-20261116" / "legi").is_dir()
    assert main(["sync", "--no-download", "--key", str(keys[0]), "--tarballs", str(legi_tarballs),
                 "--out", str(out)]) == 1
    assert "archive globale CONSTIT" in capsys.readouterr().err


def test_cli_sync_unknown_fonds(keys, capsys):
    with pytest.raises(SystemExit):
        main(["sync", "--no-download", "--fonds", "legi,inconnu", "--key", str(keys[0])])
    assert "fonds attendus" in capsys.readouterr().err


def test_cli_allowed_signers_from_environment(monkeypatch, tmp_path, keys, capsys):
    monkeypatch.setenv("LEGICLONE_ALLOWED_SIGNERS", str(keys[2]))
    assert main(["import", "bundle", str(tmp_path / "absent")]) == 1
    assert "n'est pas un répertoire" in capsys.readouterr().err
