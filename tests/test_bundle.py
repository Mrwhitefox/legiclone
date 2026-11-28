import hashlib
import json
import shutil
import tomllib
from pathlib import Path

import pytest

import legiclone
from legiclone.__main__ import main
from legiclone.bundle import (
    MANIFEST, NAMESPACE, SIG, SIGNER_IDENTITY, SUMS, BundleError, build_bundle, import_bundle,
    select_legi_archives, ssh_keygen, verify_bundle,
)
from legiclone.store.legi import LegiStore
from tests.conftest import DELTA_ARCHIVE, GLOBAL_ARCHIVE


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
def signed_bundle(legi_tarballs, keys, tmp_path_factory):
    return build_bundle(legi_tarballs, tmp_path_factory.mktemp("bundles"), keys[0])


@pytest.fixture
def bundle_copy(signed_bundle, tmp_path):
    return Path(shutil.copytree(signed_bundle, tmp_path / signed_bundle.name))


def test_version_matches_pyproject():
    pyproject = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text())
    assert legiclone.__version__ == pyproject["project"]["version"]


def test_select_ignores_archives_before_latest_global(tmp_path, legi_tarballs):
    for name in (GLOBAL_ARCHIVE, DELTA_ARCHIVE):
        shutil.copy(legi_tarballs / name, tmp_path / name)
    (tmp_path / "LEGI_20261101-000000.tar.gz").write_bytes(b"")  # before the global archive
    (tmp_path / "Freemium_legi_global_20250101-000000.tar.gz").write_bytes(b"")  # older global
    (tmp_path / "notes.txt").write_text("")
    assert select_legi_archives(tmp_path) == (GLOBAL_ARCHIVE, [DELTA_ARCHIVE])


def test_select_requires_global(tmp_path):
    (tmp_path / DELTA_ARCHIVE).write_bytes(b"")
    with pytest.raises(BundleError, match="archive globale"):
        select_legi_archives(tmp_path)


def test_bundle_layout(signed_bundle):
    assert signed_bundle.name == "legiclone-bundle-20261116"
    files = sorted(p.relative_to(signed_bundle).as_posix() for p in signed_bundle.rglob("*") if p.is_file())
    assert files == sorted([MANIFEST, SUMS, SIG, f"legi/{GLOBAL_ARCHIVE}", f"legi/{DELTA_ARCHIVE}"])
    manifest = json.loads((signed_bundle / MANIFEST).read_text())
    assert manifest["format"] == 1
    assert manifest["legiclone_version"] == legiclone.__version__
    assert manifest["fonds"]["legi"] == {
        "global": GLOBAL_ARCHIVE, "deltas": [DELTA_ARCHIVE],
        "last_update": "20261116-104909", "corpus_date": "2026-11-16",
    }
    listed = [line.split("  ", 1)[1] for line in (signed_bundle / SUMS).read_text().splitlines()]
    assert listed == sorted([MANIFEST, f"legi/{GLOBAL_ARCHIVE}", f"legi/{DELTA_ARCHIVE}"])
    assert not list(signed_bundle.parent.glob("*.tmp"))


def test_bundle_archives_unmodified(signed_bundle, legi_tarballs):
    for name in (GLOBAL_ARCHIVE, DELTA_ARCHIVE):
        assert (signed_bundle / "legi" / name).read_bytes() == (legi_tarballs / name).read_bytes()


def test_bundle_already_exists(signed_bundle, legi_tarballs, keys):
    with pytest.raises(BundleError, match="existe déjà"):
        build_bundle(legi_tarballs, signed_bundle.parent, keys[0])


def test_missing_key(legi_tarballs, tmp_path):
    with pytest.raises(BundleError, match="Clé de signature introuvable"):
        build_bundle(legi_tarballs, tmp_path, tmp_path / "absent")
    assert list(tmp_path.iterdir()) == []


def test_verify_ok(signed_bundle, keys):
    assert verify_bundle(signed_bundle, keys[1])["fonds"]["legi"]["last_update"] == "20261116-104909"


def _tamper_archive(b, keys=None):
    with open(b / "legi" / DELTA_ARCHIVE, "r+b") as f:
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


def _manifest_without_delta(b, keys):
    """Manifest that no longer lists the delta, correctly hashed and signed."""
    manifest = json.loads((b / MANIFEST).read_text())
    manifest["fonds"]["legi"]["deltas"] = []
    (b / MANIFEST).write_text(json.dumps(manifest))
    digest = hashlib.sha256((b / MANIFEST).read_bytes()).hexdigest()
    _edit_sums(b, keys, lambda s: "".join(
        f"{digest}  {MANIFEST}\n" if line.endswith(f"  {MANIFEST}") else f"{line}\n" for line in s.splitlines()
    ))


@pytest.mark.parametrize(
    "alter, message",
    [
        (_tamper_archive, "Empreinte SHA-256 invalide"),
        (lambda b, k: (b / "legi" / "LEGI_20261120-000000.tar.gz").write_bytes(b"x"), "non signés"),
        (lambda b, k: (b / "legi" / "lien").symlink_to(b / MANIFEST), "non signés"),
        (lambda b, k: (b / "legi" / DELTA_ARCHIVE).unlink(), "manquants"),
        (lambda b, k: (b / SIG).unlink(), "SHA256SUMS.sig absent"),
        (lambda b, k: (b / SUMS).write_text((b / SUMS).read_text() + f"{'0' * 64}  x\n"), "Signature du bundle invalide"),
        (lambda b, k: _edit_sums(b, k, lambda s: s + f"{'0' * 64}  ../x\n"), "ligne 4 invalide"),
        (lambda b, k: _edit_sums(b, k, lambda s: s + f"{'0' * 64}  /etc/passwd\n"), "ligne 4 invalide"),
        (lambda b, k: _edit_sums(b, k, lambda s: s.replace("  ", " ", 1)), "ligne 1 invalide"),
        (_manifest_without_delta, "MANIFEST.json ne correspond pas"),
    ],
    ids=["archive-modifiee", "fichier-en-trop", "lien-symbolique", "fichier-manquant", "signature-absente",
         "sums-modifie", "chemin-parent", "chemin-absolu", "ligne-mal-formee", "manifest-incoherent"],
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
    db, fts = tmp_path / "legi.sqlite", tmp_path / "legi-fts.sqlite"
    manifest, corpus = import_bundle(signed_bundle, keys[1], db, fts, quiet=True)
    assert corpus.last_update == manifest["fonds"]["legi"]["last_update"] == "20261116-104909"
    with LegiStore(db, fts) as store:
        assert store.search_available
    # re-importing the same bundle is idempotent: legi.py skips the archives already applied
    _, again = import_bundle(signed_bundle, keys[1], db, fts, quiet=True)
    assert again == corpus


def test_import_refused_bundle_leaves_no_database(bundle_copy, keys, tmp_path):
    _tamper_archive(bundle_copy, keys)
    with pytest.raises(BundleError):
        import_bundle(bundle_copy, keys[1], tmp_path / "legi.sqlite", tmp_path / "legi-fts.sqlite")
    assert not (tmp_path / "legi.sqlite").exists()


def test_cli_sync_and_import(legi_tarballs, keys, tmp_path, capsys):
    # private copy: the bundle hard-links the archives, and this test alters one of them
    tarballs = Path(shutil.copytree(legi_tarballs, tmp_path / "tarballs"))
    out = tmp_path / "bundles"
    assert main(["sync", "--no-download", "--key", str(keys[0]), "--tarballs", str(tarballs),
                 "--out", str(out)]) == 0
    bundle = out / "legiclone-bundle-20261116"
    assert "Bundle signé" in capsys.readouterr().out
    _tamper_archive(bundle)
    assert main(["import", "bundle", str(bundle), "--allowed-signers", str(keys[1]),
                 "--db", str(tmp_path / "legi.sqlite"), "--fts", str(tmp_path / "legi-fts.sqlite")]) == 1
    assert "Bundle refusé : Empreinte SHA-256 invalide" in capsys.readouterr().err


def test_cli_allowed_signers_from_environment(monkeypatch, tmp_path, keys, capsys):
    monkeypatch.setenv("LEGICLONE_ALLOWED_SIGNERS", str(keys[2]))
    assert main(["import", "bundle", str(tmp_path / "absent")]) == 1
    assert "n'est pas un répertoire" in capsys.readouterr().err
