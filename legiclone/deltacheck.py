"""Nightly check of the latest DILA deltas (ROADMAP step 6, ADR 0011).

Detects a change of the DILA format before it breaks a real import::

    python -m legiclone.deltacheck download .deltas   # with network: latest delta of each fonds
    python -m legiclone.deltacheck check .deltas      # without network: import it on the test fixtures

`check` imports, for each fonds, the global archive of `tests/fixtures/` followed by the downloaded delta, into
temporary databases. It fails when the import fails or does not reach the date of the delta. The XML paths
(elements and attributes) of the delta that the fixtures of the fonds never use are reported as warnings: a new
element may be benign, but it is the first sign of a format change.
Only `download` uses the network; it is never called by the application.
"""

import argparse
import os
import shutil
import sys
import tarfile
import tempfile
import urllib.parse
from pathlib import Path

import requests
from lxml import etree, html

from legiclone.bundle import ALL_FONDS, FONDS_SPECS

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
DILA_URL = "https://echanges.dila.gouv.fr/OPENDATA"
_CHUNK = 1 << 20


class DeltaCheckError(Exception):
    """The latest delta cannot be downloaded or found."""


def latest_delta(index_html, fonds):
    """Name of the most recent delta archive of `fonds` linked from a DILA directory listing, or None."""
    spec = FONDS_SPECS[fonds]
    names = {urllib.parse.unquote(href.rsplit("/", 1)[-1]) for href in html.fromstring(index_html).xpath("//a/@href")}
    deltas = [(m["date"], name) for name in names if (m := spec.delta_re.fullmatch(name))]
    return max(deltas)[1] if deltas else None


def download_latest(out_dir, fonds):
    """Download the latest delta of `fonds` into `out_dir/<fonds>/` (connected side only). Returns its path."""
    base = f"{DILA_URL}/{FONDS_SPECS[fonds].label}/"
    with requests.Session() as http:
        r = http.get(base, timeout=60)
        r.raise_for_status()
        name = latest_delta(r.text, fonds)
        if name is None:
            raise DeltaCheckError(f"Aucun delta {FONDS_SPECS[fonds].label} dans {base}.")
        dest = Path(out_dir, fonds, name)
        if dest.exists():
            return dest
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        with http.get(base + name, stream=True, timeout=60) as r, open(part, "wb") as f:
            r.raise_for_status()
            f.writelines(r.iter_content(_CHUNK))
        part.rename(dest)
        return dest


def xml_paths(archive):
    """Set of the XML paths of the documents of a DILA archive: `ROOT/CHILD` for elements, `ROOT/CHILD@attr`
    for attributes (empty files, such as some JORF `versions.xml`, are skipped). Lowercase elements are the HTML
    of the texts (`<p>`, `<br/>`…): neither they nor their content are part of the format."""
    paths = set()
    with tarfile.open(archive) as tar:
        for member in tar:
            if not (member.isfile() and member.size and member.name.endswith(".xml")):
                continue
            stack = []
            for event, el in etree.iterparse(tar.extractfile(member), events=("start", "end")):
                tag = el.tag if isinstance(el.tag, str) else None
                if event == "end":
                    stack.pop()
                    el.clear(keep_tail=True)
                    continue
                if tag is None or (stack and stack[-1] is None) or tag.lower() == tag:
                    stack.append(None)  # comment, HTML, or inside HTML
                    continue
                parent = stack[-1] if stack else None
                # recursive elements (`TM/TM/TM`) count once: their depth is data, not format
                path = parent if parent and parent.rsplit("/", 1)[-1] == tag else f"{parent}/{tag}" if parent else tag
                stack.append(path)
                paths.add(path)
                paths.update(f"{path}@{attr}" for attr in el.attrib)
    return paths


def fixture_archives(fonds, fixtures=FIXTURES):
    """The global archive and the deltas of `fonds` in `fixtures`: `(global_path, [delta_paths])`."""
    spec = FONDS_SPECS[fonds]
    names = sorted(os.listdir(fixtures))
    globals_ = [n for n in names if spec.global_re.fullmatch(n)]
    if not globals_:
        raise DeltaCheckError(f"Aucune archive globale {spec.label} dans {fixtures}.")
    return Path(fixtures, globals_[-1]), [Path(fixtures, n) for n in names if spec.delta_re.fullmatch(n)]


def check_delta(fonds, delta, fixtures=FIXTURES):
    """Import the fixture global archive of `fonds`, then `delta`, into temporary databases.

    Returns `(errors, unknown_paths)`: `errors` lists the failures, `unknown_paths` the XML paths of `delta`
    absent from the fixtures of the fonds.
    """
    spec = FONDS_SPECS[fonds]
    delta = Path(delta)
    m = spec.delta_re.fullmatch(delta.name)
    if not m:
        return [f"{delta.name} n'est pas un delta {spec.label}."], set()
    global_archive, fixture_deltas = fixture_archives(fonds, fixtures)
    errors = []
    with tempfile.TemporaryDirectory() as work:
        tarballs = Path(work, "tarballs")
        tarballs.mkdir()
        for path in (global_archive, delta):
            shutil.copy(path, tarballs / path.name)
        try:
            info = spec.import_dir(Path(work, f"{fonds}.sqlite"), tarballs, Path(work, f"{fonds}-fts.sqlite"), True)
        except Exception as e:  # noqa: BLE001 (an unexpected format may break the importer anywhere)
            errors.append(f"Import {spec.label} en échec ({type(e).__name__}) : {e}")
        else:
            if info.last_update != m["date"]:
                errors.append(f"Corpus {spec.label} au {info.last_update} après import, attendu {m['date']}.")
    known = set()
    for path in (global_archive, *fixture_deltas):
        known |= xml_paths(path)
    try:
        return errors, xml_paths(delta) - known
    except (etree.XMLSyntaxError, tarfile.TarError) as e:
        return [*errors, f"Archive {delta.name} illisible : {e}"], set()


def _download(args):
    status = 0
    for fonds in args.fonds:
        try:
            print(f"{FONDS_SPECS[fonds].label} : {download_latest(args.dir, fonds).name}")
        except (requests.RequestException, OSError, DeltaCheckError) as e:  # report every fonds, then fail
            print(f"{FONDS_SPECS[fonds].label} : téléchargement impossible : {e}", file=sys.stderr)
            status = 1
    return status


def _check(args):
    status, report = 0, ["# Contrôle des derniers deltas DILA", ""]
    for fonds in args.fonds:
        label = FONDS_SPECS[fonds].label
        deltas = sorted(Path(args.dir, fonds).glob("*.tar.gz")) if Path(args.dir, fonds).is_dir() else []
        if not deltas:
            errors, unknown, name = [f"Aucun delta {label} dans {Path(args.dir, fonds)}."], set(), "—"
        else:
            name = deltas[-1].name
            errors, unknown = check_delta(fonds, deltas[-1], args.fixtures)
        status |= bool(errors)
        report.append(f"## {label} : {'ÉCHEC' if errors else 'OK'} ({name})")
        report += [f"- {e}" for e in errors]
        if unknown:
            report.append(f"- Avertissement : {len(unknown)} chemin(s) XML absent(s) des fixtures :")
            report += [f"  - `{p}`" for p in sorted(unknown)]
        report.append("")
    text = "\n".join(report)
    print(text)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as f:
            f.write(text + "\n")
    return status


def _fonds_list(value):
    fonds = [f.strip().lower() for f in value.split(",") if f.strip()]
    if unknown := [f for f in fonds if f not in FONDS_SPECS]:
        raise argparse.ArgumentTypeError(f"fonds inconnu(s) : {', '.join(unknown)}")
    return fonds


def main(argv=None):
    p = argparse.ArgumentParser(prog="legiclone.deltacheck", description="Contrôle des derniers deltas DILA.")
    sub = p.add_subparsers(dest="command", required=True)
    for name, help_ in (("download", "télécharger le dernier delta de chaque fonds (réseau)"),
                        ("check", "importer chaque delta sur les fixtures (sans réseau)")):
        s = sub.add_parser(name, help=help_)
        s.add_argument("dir", type=Path, help="répertoire des deltas (un sous-répertoire par fonds)")
        s.add_argument("--fonds", type=_fonds_list, default=list(ALL_FONDS), help="liste séparée par des virgules")
    sub.choices["check"].add_argument("--fixtures", type=Path, default=FIXTURES, help="archives de test")
    args = p.parse_args(argv)
    return _download(args) if args.command == "download" else _check(args)


if __name__ == "__main__":
    sys.exit(main())
