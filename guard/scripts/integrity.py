"""Protected-file check (PRD INV-10).

``manifest`` is run in the management lane at each approved commit and writes
the SHA-256 of every protected file. ``check`` is run at PREOPEN and compares
the files on disk with that manifest; any difference is an integrity failure.

Protected: ``scripts/``, ``agents/``, the four data files, ``docs/PRD.md`` and
``docs/risk-policy.v1.md``. Compiled caches are ignored.

Standard library only; no network and no clock reads (PRD NFR-01, NFR-06).

Command line::

    python scripts/integrity.py manifest [--root .] [--manifest data/manifest.json]
    python scripts/integrity.py check [--root .] [--manifest data/manifest.json] \
        [--run-dir runs/2026-11-20/0902] [--now 2026-11-20T14:02:10Z]

``check`` writes ``integrity.json`` to the run directory when one is given,
prints the same document, and exits 0 if every file matches, 1 if any file is
changed, missing or unexpected, and 2 if the manifest cannot be read.
"""

import argparse
import hashlib
import json
import os
import sys

import strategy_orb as orb

ALGORITHM = "sha256"
PROTECTED_DIRS = ("scripts", "agents")
PROTECTED_FILES = (
    "data/config.json",
    "data/operator.json",
    "data/universe.json",
    "data/calendar.json",
    "docs/PRD.md",
    "docs/risk-policy.v1.md",
)
IGNORED_DIRS = ("__pycache__",)
IGNORED_SUFFIXES = (".pyc", ".pyo")
DEFAULT_MANIFEST = "data/manifest.json"


class IntegrityError(orb.StrategyError):
    """The manifest is missing or invalid."""


def protected_paths(root):
    """Relative POSIX paths of every protected file present under ``root``."""
    found = set()
    for folder in PROTECTED_DIRS:
        base = os.path.join(root, folder)
        for current, folders, files in os.walk(base):
            folders[:] = sorted(name for name in folders if name not in IGNORED_DIRS)
            for name in files:
                if name.endswith(IGNORED_SUFFIXES):
                    continue
                relative = os.path.relpath(os.path.join(current, name), root)
                found.add(relative.replace(os.sep, "/"))
    for relative in PROTECTED_FILES:
        if os.path.isfile(os.path.join(root, *relative.split("/"))):
            found.add(relative)
    return sorted(found)


def digest(path):
    hasher = hashlib.new(ALGORITHM)
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            hasher.update(block)
    return hasher.hexdigest()


def build_manifest(root):
    files = {
        relative: digest(os.path.join(root, *relative.split("/")))
        for relative in protected_paths(root)
    }
    missing = [relative for relative in PROTECTED_FILES if relative not in files]
    if missing:
        raise IntegrityError("protected file is missing: " + ", ".join(missing))
    return {"algorithm": ALGORITHM, "files": files}


def compare(root, manifest, now_text=None):
    """Return the ``integrity.json`` document."""
    if not isinstance(manifest, dict) or manifest.get("algorithm") != ALGORITHM:
        raise IntegrityError("manifest algorithm is not " + ALGORITHM)
    recorded = manifest.get("files")
    if not isinstance(recorded, dict) or not recorded:
        raise IntegrityError("manifest lists no files")
    present = protected_paths(root)
    changed = []
    missing = []
    for relative in sorted(recorded):
        path = os.path.join(root, *relative.split("/"))
        if not os.path.isfile(path):
            missing.append(relative)
        elif digest(path) != recorded[relative]:
            changed.append(relative)
    unexpected = [relative for relative in present if relative not in recorded]
    document = {
        "ok": not (changed or missing or unexpected),
        "algorithm": ALGORITHM,
        "checked": len(recorded),
        "changed": changed,
        "missing": missing,
        "unexpected": unexpected,
    }
    if now_text is not None:
        orb.parse_now(now_text)
        document = dict({"now": now_text}, **document)
    return document


def main(argv=None):
    parser = argparse.ArgumentParser(description="Protected-file check (PRD INV-10).")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("manifest", "check"):
        command = commands.add_parser(name)
        command.add_argument("--root", default=".", help="project root")
        command.add_argument("--manifest", help="manifest path")
        if name == "check":
            command.add_argument("--run-dir", help="run directory for integrity.json")
            command.add_argument("--now", help="UTC time, ISO 8601 ending in Z")

    try:
        args = parser.parse_args(argv)
        path = args.manifest or os.path.join(args.root, *DEFAULT_MANIFEST.split("/"))
        if args.command == "manifest":
            document = build_manifest(args.root)
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            orb.write_json(path, document)
            outcome = {"ok": True, "files": len(document["files"])}
        else:
            outcome = compare(args.root, orb.load_json(path), args.now)
            if args.run_dir:
                os.makedirs(args.run_dir, exist_ok=True)
                orb.write_json(os.path.join(args.run_dir, "integrity.json"), outcome)
        json.dump(outcome, sys.stdout, ensure_ascii=False, separators=(",", ":"))
        sys.stdout.write("\n")
    except (orb.StrategyError, OSError, ValueError) as exc:
        print(f"integrity: {exc}", file=sys.stderr)
        return 2
    return 0 if outcome["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
