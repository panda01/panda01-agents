#!/usr/bin/env python3
"""Fail when the plugin changes without a version bump.

Installed copies of a plugin that sets ``version`` update only when that
string changes, so a change that ships without a bump never reaches anyone.

    python3 tools/ci/check_version.py --branch <name> --default-branch master [--before <sha>]

The change is measured against:

* on the default branch, the commit before the push (``--before``), or the
  parent commit when that is missing (a manual run, a new branch);
* on any other branch, where it forked from the default branch, so a branch
  needs one bump in total, not one per push.

Checks:

1. ``.claude-plugin/plugin.json`` has a semantic version (``MAJOR.MINOR.PATCH``).
2. The marketplace entry sets no ``version``: ``plugin.json`` would override it.
3. The version never goes down.
4. If any shipped file changed, the version went up.  Every file ships except
   those under ``DEV_ONLY``, which Claude Code never loads from a plugin.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

PLUGIN = "panda01-agents"
MANIFEST = ".claude-plugin/plugin.json"
MARKETPLACE = ".claude-plugin/marketplace.json"

# Paths that are part of this repository but not of the plugin Claude Code loads.
DEV_ONLY_DIRS = ("tools/", ".github/", ".claude/")
DEV_ONLY_FILES = {"AI_JOURNAL.md", "README.md", ".gitignore", "LICENSE"}

# https://semver.org, section "Is there a suggested regular expression".
SEMVER = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
    r"(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$"
)
NO_COMMIT = "0" * 40


def semver_key(version: str) -> tuple:
    """Sort key with semver precedence: a pre-release sorts before its release,
    numeric identifiers compare as numbers and before alphanumeric ones, and
    build metadata is ignored.  Raises ValueError for anything else."""
    m = SEMVER.match(version)
    if not m:
        raise ValueError(f"not a semantic version: {version!r}")
    core = tuple(int(x) for x in m.group(1, 2, 3))
    if m.group(4) is None:
        return core, (1,)
    ids = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in m.group(4).split("."))
    return core, (0, ids)


def is_dev_only(path: str) -> bool:
    return path in DEV_ONLY_FILES or path.startswith(DEV_ONLY_DIRS)


def problems(head_manifest: dict | None, head_market: dict | None,
             base_version: str | None, changed: list[str]) -> list[str]:
    """Everything wrong with the change; empty when it may ship."""
    out: list[str] = []
    version = (head_manifest or {}).get("version")
    if not isinstance(version, str) or not version:
        return [f"{MANIFEST} has no \"version\". Add one, such as \"1.0.0\"."]
    try:
        head_key = semver_key(version)
    except ValueError as e:
        return [f"{MANIFEST}: {e}. Use MAJOR.MINOR.PATCH, such as \"1.0.0\"."]

    for entry in (head_market or {}).get("plugins", []):
        if isinstance(entry, dict) and entry.get("name") == PLUGIN and "version" in entry:
            out.append(f"{MARKETPLACE} sets a version for {PLUGIN}. Remove it: {MANIFEST} takes "
                       "precedence, so the version belongs only there.")

    base_key = None
    if base_version is not None:
        try:
            base_key = semver_key(base_version)
        except ValueError:
            base_key = None  # the base had no usable version: any valid one is a step up
    if base_key is not None and head_key < base_key:
        out.append(f"The version went down, from {base_version} to {version}.")

    shipped = [p for p in changed if not is_dev_only(p)]
    if shipped and base_key is not None and not head_key > base_key:
        listed = "\n".join(f"  - {p}" for p in shipped)
        out.append(f"These plugin files changed but the version is still {version}. Bump it in "
                   f"{MANIFEST}, or installed copies will never get the change:\n{listed}")
    return out


# --------------------------------------------------------------------------- git


def git(*args: str) -> str | None:
    done = subprocess.run(["git", *args], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else None


def is_commit(ref: str | None) -> bool:
    return bool(ref) and ref != NO_COMMIT and git("cat-file", "-e", f"{ref}^{{commit}}") is not None


def choose_base(branch: str, default_branch: str, before: str | None) -> str | None:
    """The commit the change is measured against; None when there is none."""
    if branch == default_branch:
        if is_commit(before):
            return before
        return git("rev-parse", "HEAD^") if is_commit("HEAD^") else None
    for ref in (f"origin/{default_branch}", default_branch):
        if is_commit(ref):
            return git("merge-base", "HEAD", ref)
    return None


def json_at(ref: str, path: str):
    text = git("show", f"{ref}:{path}")
    if text is None:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--branch", required=True)
    parser.add_argument("--default-branch", required=True)
    parser.add_argument("--before", help="the commit before the push, if any")
    args = parser.parse_args(argv)

    root = Path(git("rev-parse", "--show-toplevel") or ".")
    head_manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    head_market = json.loads((root / MARKETPLACE).read_text(encoding="utf-8"))

    base = choose_base(args.branch, args.default_branch, args.before)
    if base is None:
        print("No earlier commit to compare with: checking the version format only.")
        base_version, changed = None, []
    else:
        base_manifest = json_at(base, MANIFEST)
        base_version = base_manifest.get("version") if isinstance(base_manifest, dict) else None
        diff = git("diff", "--name-only", base, "HEAD")
        if diff is None:
            print(f"error: could not diff {base}..HEAD", file=sys.stderr)
            return 2
        changed = diff.splitlines()
        print(f"Compared with {base[:12]} (version {base_version or 'none'}); {len(changed)} files changed.")

    found = problems(head_manifest, head_market, base_version, changed)
    for p in found:
        print(f"error: {p}", file=sys.stderr)
    if not found:
        print(f"Version {head_manifest['version']} is fine.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
