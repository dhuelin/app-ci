#!/usr/bin/env bash
# Self-test for tools/check-migrations.py, in a throwaway git repository.
set -euo pipefail
checker=$(cd "$(dirname "$0")/../.." && pwd)/tools/check-migrations.py
work=$(mktemp -d); out=$(mktemp)
trap 'rm -rf "$work" "$out"' EXIT
cd "$work"
git init -q -b dev
git config user.name test
git config user.email test@example.com
commit() { git add -A && git commit -q -m "$1"; }

ok() { python3 "$checker" "$@" >"$out" 2>&1 || { echo "must pass: $*"; cat "$out"; exit 1; }; }
fails() { # fails <expected text> <arguments>
  local expect=$1; shift
  if python3 "$checker" "$@" >"$out" 2>&1; then echo "must fail ($expect): $*"; exit 1; fi
  grep -qF -- "$expect" "$out" || { echo "missing: $expect"; cat "$out"; exit 1; }
}

mkdir flyway d1
echo a > flyway/V1__a.sql; echo b > flyway/V2__b.sql; echo r > flyway/R__view.sql
echo a > d1/0001_a.sql; echo b > d1/0009_b.sql
commit base
ok flyway; ok d1
fails 'no folder' missing

git checkout -q -b work
echo c > flyway/V3__c.sql; echo c > d1/0010_c.sql; echo r2 > flyway/R__view.sql
ok flyway --base dev; ok d1 --base dev   # not committed yet
commit work
ok flyway --base dev; ok d1 --base dev

# dev moves on with the same numbers: no deletion here, but a clash.
git checkout -q dev
echo x > flyway/V3__x.sql; echo x > d1/0010_x.sql; commit other
git checkout -q work
ok flyway
fails 'V3__c.sql is new here, but dev already goes up to 3: renumber it, 4 is free' flyway --base dev
fails '0010_c.sql is new here, but dev already goes up to 10: renumber it, 11 is free' d1 --base dev
if grep -q deleted "$out"; then echo "what merged into dev was called deleted"; exit 1; fi
git merge -q --no-edit dev
fails 'number 3 is used by 2 files: V3__c.sql, V3__x.sql' flyway
fails 'number 10 is used by 2 files' d1

git checkout -q -B edits dev
echo changed > flyway/V1__a.sql; git mv flyway/V2__b.sql flyway/V4__b.sql
fails 'V1__a.sql is on dev and was changed here' flyway --base dev
fails 'V2__b.sql is on dev and was deleted or renamed here' flyway --base dev
git reset -q --hard
echo z > flyway/v5_z.sql
fails 'v5_z.sql: neither' flyway
echo "check-migrations self-test OK"
