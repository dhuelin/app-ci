#!/usr/bin/env python3
"""Check the numbered database migrations of an app.

Two pull requests that are each green can still add a migration with the same
number: each was tested against the dev it started from. Flyway then refuses
to start, and Cloudflare D1 applies both in an order nobody chose.

    check-migrations.py FOLDER
    git fetch origin dev && check-migrations.py FOLDER --base origin/dev

FOLDER is relative to the current directory, inside a git repository. Names:

  Flyway  V12__add_table.sql (R__name.sql, repeatable, has no number)
  D1      0012_add_table.sql

Fails when two files share a number or a .sql file fits neither shape.

With --base also fails when this branch
  - adds a migration whose number is not above every number on the base, or
  - changes, renames or deletes one that is on the base. It may have run
    already: Flyway stops at the changed checksum, D1 never runs it again.
Run it right before merging, against a freshly fetched base: a check from when
the pull request was opened knows nothing of what merged since.
"""
import argparse
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

FLYWAY = re.compile(r"^V(\d+(?:[._]\d+)*)__.+\.sql$")
REPEATABLE = re.compile(r"^R__.+\.sql$")
D1 = re.compile(r"^(\d+)_.+\.sql$")


def version(name):
    match = FLYWAY.match(name) or D1.match(name)
    if not match:
        return None
    parts = [int(part) for part in re.split(r"[._]", match.group(1))]
    while len(parts) > 1 and parts[-1] == 0:  # Flyway: 41.0 is 41
        parts.pop()
    return tuple(parts)


def shown(v):
    return ".".join(map(str, v))


def git(*args):
    try:
        return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout
    except subprocess.CalledProcessError as e:
        sys.exit(f"Migrations: git {' '.join(args)} failed: {e.stderr.strip()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--base", metavar="REF")
    args = parser.parse_args()
    if not args.folder.is_dir():
        sys.exit(f"Migrations: no folder {args.folder}")

    problems = []
    by_version = defaultdict(list)
    for path in sorted(args.folder.glob("*.sql")):
        v = version(path.name)
        if v is not None:
            by_version[v].append(path.name)
        elif not REPEATABLE.match(path.name):
            problems.append(f"{path.name}: neither V<number>__<name>.sql (Flyway) nor <number>_<name>.sql (D1)")
    if not by_version:
        problems.append(f"no numbered migration in {args.folder}: is the folder right?")
    for v, names in sorted(by_version.items()):
        if len(names) > 1:
            problems.append(f"number {shown(v)} is used by {len(names)} files: {', '.join(names)}")

    if args.base:
        listing = git("ls-tree", "--name-only", args.base, "--", f"{args.folder.as_posix()}/")
        on_base = {Path(line).name for line in listing.splitlines()}
        highest = max((v for v in map(version, on_base) if v is not None), default=())
        # New = in the folder but not on the base. Right for a branch reused
        # after a squash merge and for files not committed yet.
        new = [name for _, names in sorted(by_version.items()) for name in names if name not in on_base]
        next_free = highest[0] + 1 if highest else 1
        for name in new:
            if version(name) <= highest:
                problems.append(f"{name} is new here, but {args.base} already goes up to {shown(highest)}: "
                                f"renumber it, {next_free} is free")
                next_free += 1
        # Against the common ancestor, so that what merged into the base since
        # does not look like a deletion here.
        fork = git("merge-base", args.base, "HEAD").strip()
        changes = git("diff", "--no-renames", "--name-status", "--diff-filter=MD", fork, "--", str(args.folder))
        for line in changes.splitlines():
            status, path = line.split("\t", 1)
            name = Path(path).name
            if name in on_base and version(name) is not None:
                what = "deleted or renamed" if status == "D" else "changed"
                problems.append(f"{name} is on {args.base} and was {what} here: leave it, add a new migration")

    if problems:
        print("Migrations:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    against = f"; new ones come after {args.base}'s, old ones are untouched" if args.base else ""
    print(f"Migrations: {len(by_version)}, each with its own number{against}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
