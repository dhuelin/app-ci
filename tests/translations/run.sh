#!/usr/bin/env bash
# Self-test for tools/check-translations.py: good/ passes, bad/ reports every
# line of expected-bad.txt. Fixtures come from make-fixtures.py.
set -euo pipefail
cd "$(dirname "$0")"
checker=../../tools/check-translations.py
python3 "$checker" good/l10n.json
if out=$(python3 "$checker" bad/l10n.json 2>&1); then echo "bad/ passed but must fail"; exit 1; fi
status=0
while IFS= read -r expect; do
  grep -qF -- "$expect" <<<"$out" || { echo "missing: $expect"; status=1; }
done < expected-bad.txt
[ $status = 0 ] || { echo "--- checker said:"; echo "$out"; exit 1; }
echo "check-translations self-test OK ($(wc -l < expected-bad.txt) planted problems found)"
