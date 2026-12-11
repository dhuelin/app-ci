#!/usr/bin/env python3
"""Checks every translation of an app against its source language.

A missing translation is invisible: every platform falls back to the source
language, so a German build with half its copy missing looks like a German
build with some English in it. A wrong placeholder is worse: on iOS a format
with more specifiers than arguments reads past the argument list and crashes.
This script says so in CI instead.

Driven by `l10n.json` at the root of the app repository:

    {
      "source": "en",
      "languages": ["de", "fr"],
      "declarations": {
        "android": "android/app/src/main/res/xml/locales_config.xml",
        "ios": "ios/App/App/Info.plist"
      },
      "catalogues": [
        {"name": "ios", "format": "xcstrings",
         "path": "ios/MyApp/Resources/Localizable.xcstrings"},
        {"name": "android", "format": "android",
         "base": "android/app/src/main/res/values/strings.xml",
         "translations": {"de": "android/app/src/main/res/values-de/strings.xml",
                          "fr": "android/app/src/main/res/values-fr/strings.xml"}},
        {"name": "web", "format": "json", "base": "web/src/locales/en.json",
         "translations": {"de": "web/src/locales/de.json", "fr": "web/src/locales/fr.json"}}
      ]
    }

`languages` are the translations the app ships (not the source). Every
catalogue must cover all of them. Formats: `xcstrings` (one String Catalog
holding every language), `strings` (Apple .strings, one file per language),
`android` (strings.xml with <plurals>), `json` (nested or flat; ICU
`{name}` / `{n, plural, ...}` or i18next `{{name}}` and `_one`/`_other` keys).

`declarations` (optional) are where the OS learns which languages exist:
Android's locales_config.xml (per-app language setting) and, for apps whose
copy is not in .lproj folders (Capacitor, React Native), CFBundleLocalizations
in Info.plist. Each must list the source and every language.

Checked:
- every source key has a non-empty translation; extra keys are reported
  (usually a key reworded on one side only);
- placeholders match: printf specifiers as a multiset (order may change),
  named placeholders as a set;
- plurals: a translated plural has an `other` form;
- every language is declared to the OS.

    python3 tools/check-translations.py [path/to/l10n.json]
"""

from __future__ import annotations

import json
import plistlib
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

PRINTF = re.compile(r"%(?:\d+\$)?(?:lld|ld|lu|[sdfi@])")
# {name}, {count, plural, ...} (ICU) and {{name}} (i18next). Apostrophe-quoted
# ICU literals are rare enough in app copy to ignore.
NAMED = re.compile(r"\{\{?\s*([A-Za-z_][\w.]*)\s*(?:\}|,)")
PLURAL_SUFFIX = re.compile(r"_(zero|one|two|few|many|other)$")
STRINGS_ENTRY = re.compile(r'^\s*"((?:[^"\\]|\\.)*)"\s*=\s*"((?:[^"\\]|\\.)*)"\s*;\s*$')

Entries = dict[str, str]


# ---------- readers: each returns {key: text}; plural forms as key[form] ----------

def read_strings(path: Path) -> Entries:
    entries: Entries = {}
    inside_comment = False
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if inside_comment:
            inside_comment = "*/" not in line
            continue
        if not line or line.startswith("//"):
            continue
        if line.startswith("/*"):
            inside_comment = "*/" not in line
            continue
        match = STRINGS_ENTRY.match(line)
        if match:
            entries[match.group(1).replace('\\"', '"')] = match.group(2)
    return entries


def read_android(path: Path) -> Entries:
    entries: Entries = {}
    for element in ET.parse(path).getroot():
        if element.get("translatable") == "false":
            continue
        name = element.get("name")
        if element.tag == "string":
            entries[name] = "".join(element.itertext())
        elif element.tag == "plurals":
            for item in element:
                entries[f"{name}[{item.get('quantity')}]"] = "".join(item.itertext())
    return entries


def read_json(path: Path) -> Entries:
    entries: Entries = {}

    def walk(node: object, prefix: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                walk(value, f"{prefix}.{key}" if prefix else key)
        elif isinstance(node, str):
            match = PLURAL_SUFFIX.search(prefix)
            key = f"{prefix[:match.start()]}[{match.group(1)}]" if match else prefix
            entries[key] = node

    walk(json.loads(path.read_text(encoding="utf-8")), "")
    return entries


def read_xcstrings(path: Path) -> tuple[str, dict[str, Entries]]:
    """Source language and {language: entries} from one String Catalog."""
    catalog = json.loads(path.read_text(encoding="utf-8"))
    source = catalog.get("sourceLanguage", "en")
    by_language: dict[str, Entries] = {}

    def units(key: str, localization: dict) -> Entries:
        found: Entries = {}
        if "stringUnit" in localization:
            unit = localization["stringUnit"]
            if unit.get("state", "translated") in ("translated", "new") or unit.get("value"):
                found[key] = unit.get("value", "")
        for kind, variants in localization.get("variations", {}).items():
            for form, variant in variants.items():
                found.update({f"{k}[{kind}.{form}]": v for k, v in units(key, variant).items()
                              if k == key})
        return found

    for key, entry in catalog.get("strings", {}).items():
        if entry.get("shouldTranslate") is False or entry.get("extractionState") == "stale":
            continue
        localizations = entry.get("localizations", {})
        if source not in localizations:
            by_language.setdefault(source, {})[key] = key  # the key is the source text
        for language, localization in localizations.items():
            by_language.setdefault(language, {}).update(units(key, localization))
    return source, by_language


READERS = {"strings": read_strings, "android": read_android, "json": read_json}


# ---------- comparison ----------

def plural_groups(entries: Entries) -> dict[str, set[str]]:
    groups: dict[str, set[str]] = {}
    for key in entries:
        if key.endswith("]") and "[" in key:
            stem, form = key[:-1].split("[", 1)
            groups.setdefault(stem, set()).add(form.split(".")[-1])
    return groups


def compare(where: str, base: Entries, translated: Entries) -> list[str]:
    problems: list[str] = []
    base_groups, translated_groups = plural_groups(base), plural_groups(translated)

    def is_plural(key: str) -> bool:
        return key.endswith("]") and "[" in key

    for key in sorted(k for k in base.keys() - translated.keys() if not is_plural(k)):
        problems.append(f"{where} {key!r} has no translation")
    for key in sorted(k for k in translated.keys() - base.keys() if not is_plural(k)):
        problems.append(f"{where} {key!r} is not in the source — reworded on one side only?")
    for stem in sorted(base_groups.keys() - translated_groups.keys()):
        problems.append(f"{where} plural {stem!r} has no translation")
    for stem in sorted(translated_groups.keys() - base_groups.keys()):
        problems.append(f"{where} plural {stem!r} is not in the source")
    for stem in sorted(base_groups.keys() & translated_groups.keys()):
        if "other" not in translated_groups[stem]:
            problems.append(f"{where} plural {stem!r} has no 'other' form")

    # Placeholders: compare each translated text with the source text of the
    # same key, or for a plural form with the source's 'other' form.
    def source_text(key: str) -> str | None:
        if key in base:
            return base[key]
        if is_plural(key):
            stem = key[:-1].split("[", 1)[0]
            others = [v for k, v in base.items() if k.startswith(stem + "[") and k.endswith("other]")]
            return others[0] if others else None
        return None

    for key in sorted(translated):
        text, source = translated[key], source_text(key)
        if source is None:
            continue
        if not text.strip() and source.strip():
            problems.append(f"{where} {key!r} is empty")
            continue
        if sorted(PRINTF.findall(text)) != sorted(PRINTF.findall(source)) and not is_plural(key):
            problems.append(f"{where} {key!r} has specifiers {sorted(PRINTF.findall(text))}, "
                            f"the source has {sorted(PRINTF.findall(source))}")
        if is_plural(key):
            # A plural form may drop the number ("one episode") but never invent one.
            extra = set(PRINTF.findall(text)) - set(PRINTF.findall(source))
            extra |= set(NAMED.findall(text)) - set(NAMED.findall(source))
            if extra:
                problems.append(f"{where} {key!r} has placeholders {sorted(extra)} the source lacks")
        elif set(NAMED.findall(text)) != set(NAMED.findall(source)):
            problems.append(f"{where} {key!r} has placeholders {sorted(set(NAMED.findall(text)))}, "
                            f"the source has {sorted(set(NAMED.findall(source)))}")
    return problems


def matches(tag: str, declared: set[str]) -> bool:
    """pt matches pt-BR and the other way round; Android writes pt-rBR."""
    tag = tag.lower()
    return any(d == tag or d.split("-")[0] == tag or tag.split("-")[0] == d for d in declared)


def declared_languages(kind: str, path: Path) -> set[str]:
    if kind == "android":
        ns = "{http://schemas.android.com/apk/res/android}name"
        return {e.get(ns, "").lower().replace("-r", "-") for e in ET.parse(path).getroot()}
    if kind == "ios":
        with path.open("rb") as handle:
            return {t.lower() for t in plistlib.load(handle).get("CFBundleLocalizations", [])}
    raise ValueError(f"unknown declaration kind {kind!r} (use android or ios)")


def main() -> int:
    config_path = Path(sys.argv[1] if len(sys.argv) > 1 else "l10n.json").resolve()
    root = config_path.parent
    config = json.loads(config_path.read_text(encoding="utf-8"))
    source = config.get("source", "en")
    languages: list[str] = config.get("languages", [])
    problems: list[str] = []
    summary: list[str] = []

    for catalogue in config.get("catalogues", []):
        name, fmt = catalogue["name"], catalogue["format"]
        if fmt == "xcstrings":
            path = root / catalogue["path"]
            if not path.exists():
                problems.append(f"[{name}] no String Catalog at {catalogue['path']}")
                continue
            catalog_source, by_language = read_xcstrings(path)
            base = by_language.get(catalog_source, {})
            for language in languages:
                problems += compare(f"[{name} {language}]", base, by_language.get(language, {}))
        elif fmt in READERS:
            base_path = root / catalogue["base"]
            if not base_path.exists():
                problems.append(f"[{name}] no source catalogue at {catalogue['base']}")
                continue
            base = READERS[fmt](base_path)
            translations = catalogue.get("translations", {})
            for language in languages:
                if language not in translations:
                    problems.append(f"[{name}] l10n.json names no {language} file")
                    continue
                path = root / translations[language]
                if not path.exists():
                    problems.append(f"[{name} {language}] no catalogue at {translations[language]}")
                    continue
                problems += compare(f"[{name} {language}]", base, READERS[fmt](path))
        else:
            problems.append(f"[{name}] unknown format {fmt!r}")
            continue
        summary.append(f"{name}: {len(base)} entries")

    for kind, relative in config.get("declarations", {}).items():
        path = root / relative
        if not path.exists():
            problems.append(f"[{kind}] no declaration file at {relative}")
            continue
        declared = declared_languages(kind, path)
        for language in [source, *languages]:
            if not matches(language, declared):
                problems.append(f"[{kind}] {relative} does not declare {language!r}: "
                                f"the OS will not offer or report it")
        for tag in sorted(declared):
            if not any(matches(language, {tag}) for language in [source, *languages]):
                problems.append(f"[{kind}] {relative} declares {tag!r}, which l10n.json does not ship")

    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        print(f"{len(problems)} translation problem(s)", file=sys.stderr)
        return 1
    shipped = ", ".join(languages) or "no translations yet"
    print(f"translations OK ({source} → {shipped}): " + "; ".join(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
