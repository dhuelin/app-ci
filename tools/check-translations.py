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

`languages` are the translations the app ships (not the source); an app that
is translation-ready but ships only its source has `"languages": []`. Every
catalogue must cover all of them.

Formats:
- `xcstrings`: one String Catalog with every language (plural and device
  variations, substitutions). Also for `InfoPlist.xcstrings`.
- `strings`: Apple .strings, one UTF-8 or UTF-16 file per language.
- `android`: strings.xml with <plurals> and <string-array>.
- `json`: nested or flat. Plurals as ICU (`{n, plural, one {...} other {...}}`,
  the default) or, with `"plurals": "i18next"` on the catalogue, as
  `key_one` / `key_other` keys.

`declarations` (optional) are where the OS learns which languages exist:
`android` (locales_config.xml; omit it when Gradle generates the file with
generateLocaleConfig), `ios` (CFBundleLocalizations in an Info.plist, for apps
whose copy is not in .lproj folders) and `expo` (app.json:
ios.infoPlist.CFBundleLocalizations). Each must list the source and every
language.

Checked:
- every source key has a translation, which is not empty and not marked
  "needs review"; keys only in a translation are reported (usually reworded
  on one side only);
- printf placeholders match as (argument, type) pairs, so `%@` may become
  `%1$@`; named placeholders (`{name}`, `{{name}}`, `%#@name@`) match as sets;
- plurals: a plain string and a plural count as the same key (Japanese needs
  no plural forms); a translated plural has every CLDR category its language
  needs, its `other` (and `few`/`many`) forms keep the number, and only
  `zero`/`one`/`two` may drop it; ICU plural and select have an `other`;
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
from typing import NamedTuple

# %% first so it is skipped; then [index$] flags width .precision length type.
PRINTF = re.compile(
    r"%%|%(?:\d+\$)?#@\w+@|%(?:(\d+)\$)?[-+#0,(]*\d*(?:\.\d+)?(hh|h|ll|l|q|z|t|j|L)?([@dDiuUxXoOfFeEgGaAcCsSp])"
)
SUBSTITUTION = re.compile(r"%(?:\d+\$)?#@(\w+)@")
I18NEXT = re.compile(r"\{\{\s*([A-Za-z_][\w.]*)\s*(?:,[^}]*)?\}\}")
PLURAL_SUFFIX = re.compile(r"_(zero|one|two|few|many|other)$")
STRINGS_ENTRY = re.compile(r'"((?:[^"\\]|\\.)*)"\s*=\s*"((?:[^"\\]|\\.)*)"\s*;', re.S)
# A quoted string or a comment; comments are dropped, strings kept (a URL's // is no comment).
STRINGS_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|/\*.*?\*/|//[^\n]*', re.S)

# CLDR cardinal categories an app must give (integers and decimals), for the
# languages likely to ship. An unknown language only needs `other` and gets a
# notice, so add it here when an app ships it.
CLDR = {
    **dict.fromkeys(["en", "de", "nl", "sv", "da", "nb", "fi", "et", "el", "hu", "tr", "bg"], {"one", "other"}),
    **dict.fromkeys(["fr", "es", "it", "pt", "ca"], {"one", "many", "other"}),
    **dict.fromkeys(["ru", "uk", "pl", "cs", "sk", "lt"], {"one", "few", "many", "other"}),
    **dict.fromkeys(["hr", "sr", "bs", "ro"], {"one", "few", "other"}),
    "sl": {"one", "two", "few", "other"},
    "lv": {"zero", "one", "other"},
    **dict.fromkeys(["ja", "zh", "ko", "vi", "th", "id", "ms"], {"other"}),
    "ar": {"zero", "one", "two", "few", "many", "other"},
    "he": {"one", "two", "other"},
}
# Forms that stand for exactly one number, so their text may leave the number
# out ("One episode"). Elsewhere `one` also covers 0 (French) or 21, 31, ...
# (Slavic, Baltic), so every form must keep the number.
EXACT_FORMS = {
    **dict.fromkeys(["en", "de", "nl", "sv", "da", "nb", "fi", "et", "el", "hu", "tr", "bg", "it", "es", "ca"], {"one"}),
    "he": {"one", "two"},
    "ar": {"zero", "one", "two"},
}
EXACT_VALUES = {"=0": "zero", "=1": "one", "=2": "two"}


UNFORMATTED: set[str] = set()  # Android keys marked formatted="false"


class ConfigError(Exception):
    pass


# ---------- one text: its placeholders, and any ICU plurals inside it ----------

def printf_args(text: str) -> set[tuple[int, str]]:
    found, position = set(), 0
    for match in PRINTF.finditer(text):
        if match.group(0) == "%%" or "#@" in match.group(0):
            continue
        position += 1
        index = int(match.group(1)) if match.group(1) else position
        found.add((index, (match.group(2) or "") + match.group(3)))
    return found


class Choice(NamedTuple):
    name: str
    kind: str                 # plural, select or selectordinal
    branches: dict[str, bool]  # branch key -> its text shows the number (# or {name})


def icu(text: str) -> tuple[set[str], list[Choice], list[str]]:
    """Argument names, each plural/select, and syntax errors of an ICU message.

    Apostrophe quoting ('{literal}') is not handled; app copy rarely needs it."""
    names: set[str] = set()
    choices: list[Choice] = []
    errors: list[str] = []

    def argument(i: int) -> int:  # text[i] == "{"; returns index after the matching "}"
        end = i + 1
        while end < len(text) and text[end] not in "},{":
            end += 1
        name = text[i + 1:end].strip()
        if re.fullmatch(r"[A-Za-z_][\w.]*|\d+", name):
            names.add(name)
        if end < len(text) and text[end] == ",":
            close = end + 1
            while close < len(text) and text[close] not in "},{":
                close += 1
            kind = text[end + 1:close].strip()
            if kind in ("plural", "select", "selectordinal") and close < len(text) and text[close] == ",":
                return branches(close + 1, name, kind)
            end = close
        depth = 1  # skip whatever else (number/date styles) up to the matching brace
        while end < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[end], 0)
            end += 1
        if depth:
            errors.append(f"'{{{name}' is never closed")
        return end

    def branches(i: int, name: str, kind: str) -> int:
        keys: dict[str, bool] = {}
        while i < len(text):
            while i < len(text) and text[i].isspace():
                i += 1
            if i >= len(text) or text[i] == "}":
                break
            start = i
            while i < len(text) and not text[i].isspace() and text[i] != "{":
                i += 1
            key = text[start:i].strip()
            if key.startswith("offset:"):
                continue
            while i < len(text) and text[i].isspace():
                i += 1
            if i >= len(text) or text[i] != "{":
                errors.append(f"{kind} {name!r} branch {key!r} has no {{text}}")
                break
            before = set(names)
            body_start = i + 1
            i = body(body_start)
            shown = "#" in text[body_start:i] or name in names - before or f"{{{name}}}" in text[body_start:i]
            keys[key] = shown
        if i >= len(text):
            errors.append(f"{kind} {name!r} is never closed")
        choices.append(Choice(name, kind, keys))
        return i + 1

    def body(i: int) -> int:  # literal text until the matching "}"
        while i < len(text):
            if text[i] == "{":
                i = argument(i)
            elif text[i] == "}":
                return i + 1
            else:
                i += 1
        return i

    i = 0
    while i < len(text):
        if text[i] == "{":
            i = argument(i)
        else:
            if text[i] == "}":
                errors.append("has a '}' that closes nothing")
            i += 1
    return names, choices, errors


def named(text: str, style: str) -> set[str]:
    found = set(SUBSTITUTION.findall(text))
    if style == "icu":
        found |= icu(text)[0]
    elif style == "i18next":
        found |= set(I18NEXT.findall(text))
    return found


# ---------- readers: {key: {form: text}}; form "" is a plain string ----------

Entries = dict[str, dict[str, str]]
Problems = list[str]


def read_strings(path: Path, problems: Problems) -> Entries:
    raw = path.read_bytes()
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8-sig")
    return {m.group(1).replace('\\"', '"'): {"": m.group(2)}
            for m in STRINGS_ENTRY.finditer(strip_comments(text))}


def strip_comments(text: str) -> str:
    return STRINGS_TOKEN.sub(lambda m: m.group(0) if m.group(0).startswith('"') else "", text)


def read_android(path: Path, problems: Problems) -> Entries:
    entries: Entries = {}
    for element in ET.parse(path).getroot():
        if element.get("translatable") == "false":
            continue
        name = element.get("name")
        if element.get("formatted") == "false":
            UNFORMATTED.add(name)  # literal % signs, never passed through String.format
        if element.tag == "string":
            entries[name] = {"": "".join(element.itertext())}
        elif element.tag == "plurals":
            entries[name] = {f"plural.{i.get('quantity')}": "".join(i.itertext()) for i in element}
        elif element.tag == "string-array":
            for n, item in enumerate(element):
                entries[f"{name}[{n}]"] = {"": "".join(item.itertext())}
    return entries


def read_json(path: Path, problems: Problems, plurals: str = "icu") -> Entries:
    entries: Entries = {}

    def walk(node: object, prefix: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                walk(value, f"{prefix}.{key}" if prefix else key)
        elif isinstance(node, list):
            for n, value in enumerate(node):
                walk(value, f"{prefix}[{n}]")
        elif isinstance(node, str):
            match = PLURAL_SUFFIX.search(prefix) if plurals == "i18next" else None
            if match:
                entries.setdefault(prefix[:match.start()], {})[f"plural.{match.group(1)}"] = node
            else:
                entries[prefix] = {"": node}

    walk(json.loads(path.read_text(encoding="utf-8")), "")
    return entries


def read_xcstrings(path: Path, problems: Problems, source: str, name: str) -> tuple[str, dict[str, Entries]]:
    """Source language and {language: entries} from one String Catalog.

    Forms are variation paths, e.g. "device.iphone/plural.one"; a substitution
    is its own key "key{name}"."""
    catalog = json.loads(path.read_text(encoding="utf-8"))
    catalog_source = catalog.get("sourceLanguage", "en")
    if catalog_source != source:
        problems.append(f"[{name}] sourceLanguage is {catalog_source!r}, l10n.json says {source!r}")
    by_language: dict[str, Entries] = {}

    def collect(node: dict, path_: str, out: dict[str, str], where: str) -> None:
        if "stringUnit" in node:
            unit = node["stringUnit"]
            state, value = unit.get("state", "translated"), unit.get("value", "")
            if state == "needs_review":
                problems.append(f"{where} needs review (the source changed)")
            if value or state == "translated":
                out[path_] = value
        for kind, variants in node.get("variations", {}).items():
            for form, variant in variants.items():
                collect(variant, f"{path_}/{kind}.{form}".lstrip("/"), out, where)

    for key, entry in catalog.get("strings", {}).items():
        if entry.get("shouldTranslate") is False or entry.get("extractionState") == "stale":
            continue
        localizations = entry.get("localizations", {})
        if catalog_source not in localizations:
            by_language.setdefault(catalog_source, {})[key] = {"": key}  # the key is the text
        for language, localization in localizations.items():
            where = f"[{name} {language}] {key!r}"
            forms: dict[str, str] = {}
            collect(localization, "", forms, where)
            if forms:
                by_language.setdefault(language, {})[key] = forms
            for sub_name, sub in localization.get("substitutions", {}).items():
                sub_forms: dict[str, str] = {}
                collect(sub, "", sub_forms, f"{where} substitution {sub_name!r}")
                if sub_forms:
                    by_language.setdefault(language, {})[f"{key}{{{sub_name}}}"] = sub_forms
    return catalog_source, by_language


# ---------- comparison ----------

def split(forms: dict[str, str]) -> dict[str, dict[str, str]]:
    """{variation path without the plural step: {plural category or "": text}}."""
    groups: dict[str, dict[str, str]] = {}
    for form, text in forms.items():
        parts = form.split("/") if form else []
        plural = next((p.split(".", 1)[1] for p in parts if p.startswith("plural.")), "")
        rest = "/".join(p for p in parts if not p.startswith("plural."))
        groups.setdefault(rest, {})[plural] = text
    return groups


def compare(where: str, language: str, base: Entries, translated: Entries, style: str) -> Problems:
    problems: Problems = []
    primary = language.split("-")[0].lower()
    required = CLDR.get(primary, {"other"})
    # Apple and i18next pick `zero` for exactly 0 (except Latvian, whose zero is 10-20, 30, ...).
    exact = EXACT_FORMS.get(primary, set()) | ({"zero"} if primary != "lv" else set())

    for key in sorted(base.keys() - translated.keys()):
        problems.append(f"{where} {key!r} has no translation")
    for key in sorted(translated.keys() - base.keys()):
        problems.append(f"{where} {key!r} is not in the source — reworded on one side only?")

    for key in sorted(base.keys() & translated.keys()):
        base_groups, groups = split(base[key]), split(translated[key])
        fallback = base_groups.get("") or next(iter(base_groups.values()))
        if "" not in groups:  # one plain translation covers every device variant
            for variant in sorted(base_groups.keys() - groups.keys()):
                if not variant or variant.endswith(".other"):
                    problems.append(f"{where} {key!r} has no translation for {variant or 'the plain form'}")
        for variant, forms in groups.items():
            source_forms = base_groups.get(variant) or fallback
            label = f"{key!r}" + (f" [{variant}]" if variant else "")
            source_text = source_forms.get("other", source_forms.get("", next(iter(source_forms.values()))))
            source_is_plural = len(source_forms) > 1 or "" not in source_forms
            if len(forms) > 1 or "" not in forms or source_is_plural:
                missing = required - forms.keys() if ("" not in forms or len(forms) > 1) else required - {"other"}
                if missing:
                    problems.append(f"{where} {label} lacks plural forms {sorted(missing)} that {language} needs")
            for form, text in forms.items():
                own = source_forms.get(form, source_text)
                name = f"{where} {label}{'[' + form + ']' if form else ''}"
                if not text.strip() and own.strip():
                    problems.append(f"{name} is empty")
                    continue
                problems += placeholders(name, text, source_text, may_drop=form in exact,
                                         style=style, printf=key not in UNFORMATTED)
                if style == "icu":
                    problems += icu_problems(name, language, text, source_text, required, exact)
    return problems


def icu_problems(where: str, language: str, text: str, source: str,
                 required: set[str], exact: set[str]) -> Problems:
    problems = [f"{where} {error}" for error in icu(text)[2]]
    source_shows = {c.name: c.branches.get("other", True) for c in icu(source)[1]}
    for choice in icu(text)[1]:
        if "other" not in choice.branches:
            problems.append(f"{where} ICU {choice.kind} {choice.name!r} has no 'other' branch")
        if choice.kind != "plural":
            continue
        keys = {EXACT_VALUES.get(k, k) for k in choice.branches}
        missing = required - keys
        if missing:
            problems.append(f"{where} ICU plural {choice.name!r} lacks {sorted(missing)} that {language} needs")
        if source_shows.get(choice.name, False):
            hidden = sorted(k for k, shown in choice.branches.items()
                            if not shown and not k.startswith("=") and k not in exact)
            if hidden:
                problems.append(f"{where} ICU plural {choice.name!r} drops the number in {hidden}")
    return problems


def placeholders(where: str, text: str, source: str, may_drop: bool, style: str, printf: bool = True) -> Problems:
    problems: Problems = []
    have, want = (printf_args(text), printf_args(source)) if printf else (set(), set())
    have_n, want_n = named(text, style), named(source, style)
    if may_drop:
        extra = (have - want, have_n - want_n)
        if extra[0] or extra[1]:
            problems.append(f"{where} has placeholders {sorted(map(str, extra[0] | extra[1]))} the source lacks")
        return problems
    if have != want:
        problems.append(f"{where} has specifiers {fmt(have)}, the source has {fmt(want)}")
    if have_n != want_n:
        problems.append(f"{where} has placeholders {sorted(have_n)}, the source has {sorted(want_n)}")
    return problems


def fmt(args: set[tuple[int, str]]) -> str:
    return "[" + ", ".join(f"%{i}${t}" for i, t in sorted(args)) + "]"


def matches(tag: str, declared: set[str]) -> bool:
    """pt matches pt-BR and the other way round."""
    tag = tag.lower()
    return any(d == tag or d.split("-")[0] == tag or tag.split("-")[0] == d for d in declared)


def declared_languages(kind: str, path: Path) -> set[str]:
    if kind == "android":
        ns = "{http://schemas.android.com/apk/res/android}name"
        return {re.sub(r"-r([a-z]{2})$", r"-\1", e.get(ns, "").lower()) for e in ET.parse(path).getroot()}
    if kind == "ios":
        with path.open("rb") as handle:
            return {t.lower() for t in plistlib.load(handle).get("CFBundleLocalizations", [])}
    if kind == "expo":
        app = json.loads(path.read_text(encoding="utf-8"))
        app = app.get("expo", app) if isinstance(app, dict) else {}
        return {t.lower() for t in app.get("ios", {}).get("infoPlist", {}).get("CFBundleLocalizations", [])}
    raise ConfigError(f"unknown declaration kind {kind!r} (use android, ios or expo)")


def validate(config: object, name: str) -> None:
    if not isinstance(config, dict):
        raise ConfigError(f"{name} must be a JSON object")
    languages = config.get("languages", [])
    if not isinstance(languages, list) or not all(isinstance(l, str) for l in languages):
        raise ConfigError(f"{name}: languages must be a list of language tags, e.g. [\"de\"]")
    for catalogue in config.get("catalogues", []):
        if not isinstance(catalogue, dict):
            raise ConfigError(f"{name}: every catalogue must be an object")
        if catalogue.get("format") not in ("xcstrings", "strings", "android", "json"):
            raise ConfigError(f"{name}: catalogue {catalogue.get('name')!r} has format {catalogue.get('format')!r}; "
                              f"use xcstrings, strings, android or json")
        if catalogue.get("plurals", "icu") not in ("icu", "i18next"):
            raise ConfigError(f"{name}: catalogue {catalogue.get('name')!r} plurals must be icu or i18next")
    if not isinstance(config.get("declarations", {}), dict):
        raise ConfigError(f"{name}: declarations must be an object")


def run(config_path: Path) -> tuple[Problems, list[str], str, list[str]]:
    root = config_path.parent
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"no {config_path.name} at {config_path.parent}")
    except json.JSONDecodeError as error:
        raise ConfigError(f"{config_path.name} is not valid JSON: {error}")
    validate(config, config_path.name)
    source = config.get("source", "en")
    languages: list[str] = config.get("languages", [])
    problems: Problems = []
    for language in languages:
        if language.split("-")[0].lower() not in CLDR:
            print(f"notice: no plural table for {language!r}; only 'other' is required. "
                  f"Add it to CLDR in check-translations.py.", file=sys.stderr)
    summary: list[str] = []

    for catalogue in config.get("catalogues", []):
        name, fmt_ = catalogue.get("name", "?"), catalogue.get("format")
        style = catalogue.get("plurals", "icu") if fmt_ == "json" else "printf"
        try:
            if fmt_ == "xcstrings":
                catalog_source, by_language = read_xcstrings(root / catalogue["path"], problems, source, name)
                base = by_language.get(catalog_source, {})
                pairs = [(lang, by_language.get(lang, {})) for lang in languages]
            elif fmt_ in ("strings", "android", "json"):
                reader = {"strings": read_strings, "android": read_android,
                          "json": lambda p, pr: read_json(p, pr, catalogue.get("plurals", "icu"))}[fmt_]
                base = reader(root / catalogue["base"], problems)
                pairs = []
                for lang in languages:
                    relative = catalogue.get("translations", {}).get(lang)
                    if relative is None:
                        problems.append(f"[{name}] l10n.json names no {lang} file")
                    elif not (root / relative).exists():
                        problems.append(f"[{name} {lang}] no catalogue at {relative}")
                    else:
                        pairs.append((lang, reader(root / relative, problems)))
            else:
                problems.append(f"[{name}] unknown format {fmt_!r}")
                continue
        except KeyError as error:
            problems.append(f"[{name}] l10n.json entry lacks {error}")
            continue
        except FileNotFoundError as error:
            problems.append(f"[{name}] no catalogue at {Path(error.filename).relative_to(root)}")
            continue
        except (ET.ParseError, json.JSONDecodeError, UnicodeDecodeError) as error:
            problems.append(f"[{name}] cannot read a catalogue: {error}")
            continue
        for lang, translated in pairs:
            problems += compare(f"[{name} {lang}]", lang, base, translated, style)
        summary.append(f"{name}: {len(base)} keys")

    for kind, relative in config.get("declarations", {}).items():
        path = root / relative
        if not path.exists():
            problems.append(f"[{kind}] no declaration file at {relative}")
            continue
        try:
            declared = declared_languages(kind, path)
        except (ET.ParseError, plistlib.InvalidFileException, json.JSONDecodeError, ValueError) as error:
            problems.append(f"[{kind}] cannot read {relative}: {error}")
            continue
        for language in [source, *languages]:
            if not matches(language, declared):
                problems.append(f"[{kind}] {relative} does not declare {language!r}: "
                                f"the OS will not offer or report it")
        for tag in sorted(declared):
            if not any(matches(language, {tag}) for language in [source, *languages]):
                problems.append(f"[{kind}] {relative} declares {tag!r}, which l10n.json does not ship")
    return problems, summary, source, languages


def main() -> int:
    config_path = Path(sys.argv[1] if len(sys.argv) > 1 else "l10n.json").resolve()
    try:
        problems, summary, source, languages = run(config_path)
    except ConfigError as error:
        print(f"check-translations: {error}", file=sys.stderr)
        return 2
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
