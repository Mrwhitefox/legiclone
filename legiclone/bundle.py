"""Signed bundle of DILA archives, carried to the airgapped site (ADR 0001, 0007).

Layout::

    legiclone-bundle-AAAAMMJJ/
      MANIFEST.json   SHA256SUMS   SHA256SUMS.sig
      legi/   <global archive>  <deltas…>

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
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from legiclone import __version__
from legiclone.importers.legi import import_legi

BUNDLE_FORMAT = 1
NAMESPACE = "legiclone-bundle"
SIGNER_IDENTITY = "legiclone"
MANIFEST = "MANIFEST.json"
SUMS = "SHA256SUMS"
SIG = "SHA256SUMS.sig"

# Same archive names as legi.py's `tar2sqlite` (optional prefix such as `Freemium_`).
_LEGI_ARCHIVE_RE = re.compile(
    r"(?:.+_)?legi(?P<global>_global)?_(?P<date>[0-9]{8}-[0-9]{6})\.tar\.gz", re.IGNORECASE
)
_SUMS_LINE_RE = re.compile(r"(?P<digest>[0-9a-f]{64})  (?P<path>[^\n]+)")
_CHUNK = 1 << 20


class BundleError(Exception):
    """The bundle cannot be built, or it is invalid and must not be imported."""


def select_legi_archives(tarballs_dir):
    """Most recent LEGI global archive and the deltas after it: `(global_name, [delta_names])`."""
    archives = []
    for name in os.listdir(tarballs_dir):
        m = _LEGI_ARCHIVE_RE.fullmatch(name)
        if m and os.path.isfile(os.path.join(tarballs_dir, name)):
            archives.append((m["date"], bool(m["global"]), name))
    globals_ = sorted(a for a in archives if a[1])
    if not globals_:
        raise BundleError(f"Aucune archive globale LEGI (`*legi_global_*.tar.gz`) dans {tarballs_dir}.")
    global_date, _, global_name = globals_[-1]
    deltas = sorted(a for a in archives if not a[1] and a[0] > global_date)
    return global_name, [name for _, _, name in deltas]


def build_bundle(tarballs_dir, out_dir, key_path, now=None):
    """Build a complete signed bundle in `out_dir` from the archives of `tarballs_dir`. Returns its path."""
    global_name, deltas = select_legi_archives(tarballs_dir)
    last = deltas[-1] if deltas else global_name
    last_update = _LEGI_ARCHIVE_RE.fullmatch(last)["date"]
    bundle = Path(out_dir) / f"legiclone-bundle-{last_update[:8]}"
    if bundle.exists():
        raise BundleError(f"Le bundle {bundle} existe déjà.")
    tmp = bundle.with_name(bundle.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    (tmp / "legi").mkdir(parents=True)
    try:
        for name in [global_name, *deltas]:
            _link_or_copy(Path(tarballs_dir) / name, tmp / "legi" / name)
        manifest = {
            "format": BUNDLE_FORMAT,
            "legiclone_version": __version__,
            "created_at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
            "fonds": {
                "legi": {
                    "global": global_name,
                    "deltas": deltas,
                    "last_update": last_update,
                    "corpus_date": f"{last_update[0:4]}-{last_update[4:6]}-{last_update[6:8]}",
                }
            },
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
        legi = manifest["fonds"]["legi"]
        listed = {f"legi/{legi['global']}", *(f"legi/{d}" for d in legi["deltas"])}
    except (ValueError, KeyError, TypeError) as e:
        raise BundleError(f"{MANIFEST} invalide : {e}") from e
    if manifest.get("format") != BUNDLE_FORMAT:
        raise BundleError(f"Format de bundle non pris en charge : {manifest.get('format')!r}.")
    if listed != present - {MANIFEST}:
        raise BundleError(f"{MANIFEST} ne correspond pas aux archives du bundle.")
    return manifest


def import_bundle(bundle_dir, allowed_signers, db_path, fts_path, quiet=False):
    """Verify the bundle, then import its LEGI archives (ADR 0006). Returns `(manifest, corpus)`."""
    manifest = verify_bundle(bundle_dir, allowed_signers)
    corpus = import_legi(db_path, Path(bundle_dir) / "legi", fts_path, quiet=quiet)
    return manifest, corpus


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
        return subprocess.run(["ssh-keygen", *args], env=env, capture_output=True, text=True, **kwargs)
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
        return subprocess.run(["ssh-keygen", *args], env=env, capture_output=True, text=True, **kwargs)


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
