"""Signed bundle of DILA archives, carried to the airgapped site (ADR 0001, 0007).

Layout::

    legiclone-bundle-AAAAMMJJ/
      MANIFEST.json   SHA256SUMS   SHA256SUMS.sig
      legi/      <global archive>  <deltas…>
      constit/   <global archive>  <deltas…>
      cass/      <global archive>  <deltas…>
      jade/      <global archive>  <deltas…>
      jorf/      <global archive>  <deltas…>

One directory per fonds, each with the most recent global archive and the deltas after it.
The archives are the DILA files, unmodified. `SHA256SUMS` lists every other file of the bundle and is
signed with `ssh-keygen -Y sign` (namespace `legiclone-bundle`, signer identity `legiclone`).
No function of this module uses the network.
"""

import glob
import hashlib
import json
import os
import pwd
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from legiclone import __version__
from legiclone.importers import cass as _cass
from legiclone.importers import constit as _constit
from legiclone.importers import jade as _jade
from legiclone.importers import jorf as _jorf
from legiclone.importers.legi import LegiImportError, import_legi

BUNDLE_FORMAT = 1
NAMESPACE = "legiclone-bundle"
SIGNER_IDENTITY = "legiclone"
MANIFEST = "MANIFEST.json"
SUMS = "SHA256SUMS"
SIG = "SHA256SUMS.sig"

_SUMS_LINE_RE = re.compile(r"(?P<digest>[0-9a-f]{64})  (?P<path>[^\n]+)")
_CHUNK = 1 << 20


@dataclass(frozen=True)
class FondsSpec:
    """How the bundle selects and imports the archives of one fonds."""

    label: str  # as in the DILA file names and the messages: LEGI, CONSTIT
    global_re: re.Pattern  # full archive name; group `date`
    delta_re: re.Pattern
    import_dir: object  # (db_path, archives_dir, fts_path, quiet) -> CorpusInfo
    error: type  # import failure


FONDS_SPECS = {
    # Same archive names as legi.py's `tar2sqlite` (optional prefix such as `Freemium_`).
    "legi": FondsSpec(
        "LEGI",
        re.compile(r"(?:.+_)?legi_global_(?P<date>[0-9]{8}-[0-9]{6})\.tar\.gz", re.IGNORECASE),
        re.compile(r"(?:.+_)?legi_(?P<date>[0-9]{8}-[0-9]{6})\.tar\.gz", re.IGNORECASE),
        lambda db, d, fts, quiet: import_legi(db, d, fts, quiet=quiet),
        LegiImportError,
    ),
    # Same archive names as `legiclone.importers.constit.find_archives`.
    "constit": FondsSpec(
        "CONSTIT",
        re.compile(r"(?:.+_)?constit_global_(?P<date>[0-9]{8}-[0-9]{6})\.tar\.gz", re.IGNORECASE),
        re.compile(r"CONSTIT_(?P<date>[0-9]{8}-[0-9]{6})\.tar\.gz", re.IGNORECASE),
        lambda db, d, fts, quiet: _constit.import_constit(db, d, fts),
        _constit.ConstitImportError,
    ),
    # Same archive names as `legiclone.importers.cass.find_archives`.
    "cass": FondsSpec(
        "CASS",
        re.compile(r"(?:.+_)?cass_global_(?P<date>[0-9]{8}-[0-9]{6})\.tar\.gz", re.IGNORECASE),
        re.compile(r"CASS_(?P<date>[0-9]{8}-[0-9]{6})\.tar\.gz", re.IGNORECASE),
        lambda db, d, fts, quiet: _cass.import_cass(db, d, fts),
        _cass.CassImportError,
    ),
    # Same archive names as `legiclone.importers.jade.find_archives`.
    "jade": FondsSpec(
        "JADE",
        re.compile(r"(?:.+_)?jade_global_(?P<date>[0-9]{8}-[0-9]{6})\.tar\.gz", re.IGNORECASE),
        re.compile(r"JADE_(?P<date>[0-9]{8}-[0-9]{6})\.tar\.gz", re.IGNORECASE),
        lambda db, d, fts, quiet: _jade.import_jade(db, d, fts),
        _jade.JadeImportError,
    ),
    # Same archive names as `legiclone.importers.jorf.find_archives`.
    "jorf": FondsSpec(
        "JORF",
        re.compile(r"(?:.+_)?jorf_global_(?P<date>[0-9]{8}-[0-9]{6})\.tar\.gz", re.IGNORECASE),
        re.compile(r"JORF_(?P<date>[0-9]{8}-[0-9]{6})\.tar\.gz", re.IGNORECASE),
        lambda db, d, fts, quiet: _jorf.import_jorf(db, d, fts),
        _jorf.JorfImportError,
    ),
}
ALL_FONDS = tuple(FONDS_SPECS)
IMPORT_ERRORS = tuple({spec.error for spec in FONDS_SPECS.values()})


class BundleError(Exception):
    """The bundle cannot be built, or it is invalid and must not be imported."""


def select_archives(tarballs_dir, fonds):
    """Most recent global archive of `fonds` and the deltas after it: `(global_name, [delta_names])`."""
    spec = FONDS_SPECS[fonds]
    globals_, deltas = [], []
    for name in os.listdir(tarballs_dir):
        if not os.path.isfile(os.path.join(tarballs_dir, name)):
            continue
        if m := spec.global_re.fullmatch(name):
            globals_.append((m["date"], name))
        elif m := spec.delta_re.fullmatch(name):
            deltas.append((m["date"], name))
    if not globals_:
        raise BundleError(
            f"Aucune archive globale {spec.label} (`*{fonds}_global_*.tar.gz`) dans {tarballs_dir}."
        )
    global_date, global_name = max(globals_)
    return global_name, [name for date, name in sorted(deltas) if date > global_date]


def build_bundle(tarballs_dir, out_dir, key_path, fonds=ALL_FONDS, now=None):
    """Build a complete signed bundle of `fonds` in `out_dir` from the archives of `tarballs_dir`.

    Named after the most recent archive of all fonds. Returns its path.
    """
    if not fonds or set(fonds) - set(FONDS_SPECS):
        raise BundleError(f"Fonds à mettre dans le bundle invalides : {', '.join(fonds) or 'aucun'}.")
    entries = {}
    for name in dict.fromkeys(fonds):
        global_name, deltas = select_archives(tarballs_dir, name)
        spec = FONDS_SPECS[name]
        last_update = (spec.delta_re.fullmatch(deltas[-1]) if deltas else spec.global_re.fullmatch(global_name))["date"]
        entries[name] = {
            "global": global_name,
            "deltas": deltas,
            "last_update": last_update,
            "corpus_date": f"{last_update[0:4]}-{last_update[4:6]}-{last_update[6:8]}",
        }
    bundle = Path(out_dir) / f"legiclone-bundle-{max(e['last_update'] for e in entries.values())[:8]}"
    if bundle.exists():
        raise BundleError(f"Le bundle {bundle} existe déjà.")
    tmp = bundle.with_name(bundle.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    try:
        for name, entry in entries.items():
            (tmp / name).mkdir()
            for archive in [entry["global"], *entry["deltas"]]:
                _link_or_copy(Path(tarballs_dir) / archive, tmp / name / archive)
        manifest = {
            "format": BUNDLE_FORMAT,
            "legiclone_version": __version__,
            "created_at": (now or datetime.now(UTC)).isoformat(timespec="seconds"),
            "fonds": entries,
        }
        (tmp / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        files = sorted(p for p in _bundle_files(tmp) if p not in (SUMS, SIG))
        (tmp / SUMS).write_text("".join(f"{_sha256(tmp / p)}  {p}\n" for p in files), encoding="utf-8")
        _sign(tmp / SUMS, key_path)
    except BaseException:
        shutil.rmtree(tmp)
        raise
    tmp.rename(bundle)
    return bundle


def verify_bundle(bundle_dir, allowed_signers):
    """Check signature, digests and file list. Returns the manifest; raises `BundleError` otherwise."""
    bundle = Path(bundle_dir)
    if not bundle.is_dir():
        raise BundleError(f"{bundle} n'est pas un répertoire (une archive .tar doit d'abord être extraite).")
    for name in (SUMS, SIG, MANIFEST):
        if not (bundle / name).is_file():
            raise BundleError(f"Fichier {name} absent du bundle.")
    _verify_signature(bundle / SUMS, bundle / SIG, allowed_signers)

    expected = {}
    for n, line in enumerate((bundle / SUMS).read_text(encoding="utf-8").splitlines(), 1):
        m = _SUMS_LINE_RE.fullmatch(line)
        if not m or not _safe_relative(m["path"]) or m["path"] in (SUMS, SIG) or m["path"] in expected:
            raise BundleError(f"{SUMS}, ligne {n} invalide : {line!r}.")
        expected[m["path"]] = m["digest"]

    present = set(_bundle_files(bundle)) - {SUMS, SIG}
    if missing := sorted(set(expected) - present):
        raise BundleError(f"Fichiers manquants : {', '.join(missing)}.")
    if extra := sorted(present - set(expected)):
        raise BundleError(f"Fichiers non signés dans le bundle : {', '.join(extra)}.")
    for path, digest in sorted(expected.items()):
        if _sha256(bundle / path) != digest:
            raise BundleError(f"Empreinte SHA-256 invalide : {path}.")

    try:
        manifest = json.loads((bundle / MANIFEST).read_text(encoding="utf-8"))
        fonds = manifest["fonds"]
        listed = set()
        for name, entry in fonds.items():
            listed |= {f"{name}/{entry['global']}", *(f"{name}/{d}" for d in entry["deltas"])}
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise BundleError(f"{MANIFEST} invalide : {e}") from e
    if manifest.get("format") != BUNDLE_FORMAT:
        raise BundleError(f"Format de bundle non pris en charge : {manifest.get('format')!r}.")
    if not fonds:
        raise BundleError(f"{MANIFEST} ne contient aucun fonds.")
    if unknown := sorted(set(fonds) - set(FONDS_SPECS)):
        raise BundleError(f"Fonds inconnus dans {MANIFEST} : {', '.join(unknown)}.")
    if listed != present - {MANIFEST}:
        raise BundleError(f"{MANIFEST} ne correspond pas aux archives du bundle.")
    return manifest


def import_bundle(bundle_dir, allowed_signers, data_dir, quiet=False):
    """Verify the whole bundle, then import each of its fonds into `data_dir/<fonds>.sqlite`
    and `<fonds>-fts.sqlite` (ADR 0006, 0008). Returns `(manifest, {fonds: corpus})`."""
    manifest = verify_bundle(bundle_dir, allowed_signers)
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    corpora = {}
    for name in manifest["fonds"]:
        corpora[name] = FONDS_SPECS[name].import_dir(
            data_dir / f"{name}.sqlite", Path(bundle_dir) / name, data_dir / f"{name}-fts.sqlite", quiet
        )
    return manifest, corpora


def _bundle_files(root):
    """Relative POSIX paths of every entry of `root` (symlinks and other non-regular files included)."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        for name in filenames + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]:
            out.append(Path(dirpath, name).relative_to(root).as_posix())
    return out


def _safe_relative(path):
    p = PurePosixPath(path)
    return not p.is_absolute() and ".." not in p.parts and "\\" not in path and p.as_posix() == path


def _sha256(path):
    if path.is_symlink() or not path.is_file():
        raise BundleError(f"{path.name} n'est pas un fichier ordinaire.")
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _link_or_copy(src, dst):
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def ssh_keygen(args, **kwargs):
    """Run `ssh-keygen` (never prompts). It refuses to start when the current UID has no user entry,
    as with `user: UID:GID` in compose: nss_wrapper then provides a temporary one."""
    env = dict(os.environ)
    try:
        pwd.getpwuid(os.getuid())
        return subprocess.run(["ssh-keygen", *args], env=env, capture_output=True, text=True, check=False, **kwargs)
    except KeyError:
        pass
    libs = glob.glob("/usr/lib/*/libnss_wrapper.so") + glob.glob("/usr/lib/libnss_wrapper.so")
    if not libs:
        raise BundleError(f"Utilisateur inconnu (UID {os.getuid()}) et nss_wrapper absent : ssh-keygen ne peut pas démarrer.")
    with tempfile.TemporaryDirectory() as d:
        uid, gid = os.getuid(), os.getgid()
        Path(d, "passwd").write_text(f"legiclone:x:{uid}:{gid}:LegiClone:{tempfile.gettempdir()}:/bin/false\n")
        Path(d, "group").write_text(f"legiclone:x:{gid}:\n")
        env.update(LD_PRELOAD=libs[0], NSS_WRAPPER_PASSWD=f"{d}/passwd", NSS_WRAPPER_GROUP=f"{d}/group")
        return subprocess.run(["ssh-keygen", *args], env=env, capture_output=True, text=True, check=False, **kwargs)


def _sign(sums_path, key_path):
    if not Path(key_path).is_file():
        raise BundleError(f"Clé de signature introuvable : {key_path}.")
    r = ssh_keygen(["-q", "-Y", "sign", "-f", str(key_path), "-n", NAMESPACE, str(sums_path)],
                   stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise BundleError(f"Échec de la signature : {r.stderr.strip()}")


def _verify_signature(sums_path, sig_path, allowed_signers):
    if not Path(allowed_signers).is_file():
        raise BundleError(f"Fichier des signataires autorisés introuvable : {allowed_signers}.")
    with open(sums_path, "rb") as f:
        r = ssh_keygen(["-Y", "verify", "-f", str(allowed_signers), "-I", SIGNER_IDENTITY,
                        "-n", NAMESPACE, "-s", str(sig_path)], stdin=f)
    if r.returncode != 0:
        raise BundleError(f"Signature du bundle invalide : {(r.stderr or r.stdout).strip()}")
