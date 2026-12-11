#!/usr/bin/env bash
# Self-test for tools/check-translations.py: good/ passes, bad/ fails with every planted problem.
set -euo pipefail
cd "$(dirname "$0")"
checker=../../tools/check-translations.py
python3 "$checker" good/l10n.json
if out=$(python3 "$checker" bad/l10n.json 2>&1); then echo "bad/ passed but must fail"; exit 1; fi
for expect in "'home.title' has no translation" "'home.greeting' has placeholders" "'games' is empty" \
  "plural 'eps' has no 'other' form" "'extra' is not in the source" "'hello' has specifiers" \
  "[android de] plural 'eps' has no 'other' form" "[xc de] 'New' has no translation" \
  "does not declare 'de'" "declares 'fr'"; do
  grep -qF "$expect" <<<"$out" || { echo "missing: $expect"; echo "$out"; exit 1; }
done
echo "check-translations self-test OK"
