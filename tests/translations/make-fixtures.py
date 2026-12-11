#!/usr/bin/env python3
"""Writes the fixtures for run.sh: good/ must pass, bad/ must report every planted problem.

    python3 make-fixtures.py   # rewrite good/ and bad/ after changing a case
"""
import json
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
ANDROID_NS = 'xmlns:android="http://schemas.android.com/apk/res/android"'


def unit(value, state="translated"):
    return {"stringUnit": {"state": state, "value": value}}


def plural(**forms):
    return {"variations": {"plural": {k: unit(v) for k, v in forms.items()}}}


def write(root, files):
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, indent=1),
                        encoding="utf-8")


def android(strings):
    return f"<resources {ANDROID_NS}>{strings}</resources>\n"


def locales(*tags):
    return f"<locale-config {ANDROID_NS}>" + "".join(f'<locale android:name="{t}"/>' for t in tags) + "</locale-config>\n"


CONFIG = {
    "source": "en", "languages": ["de", "fr", "ja"],
    "declarations": {"android": "res/xml/locales_config.xml"},
    "catalogues": [
        {"name": "xc", "format": "xcstrings", "path": "Localizable.xcstrings"},
        {"name": "android", "format": "android", "base": "res/values/strings.xml",
         "translations": {l: f"res/values-{l}/strings.xml" for l in ["de", "fr", "ja"]}},
        {"name": "web", "format": "json", "base": "locales/en.json",
         "translations": {l: f"locales/{l}.json" for l in ["de", "fr", "ja"]}},
        {"name": "strings", "format": "strings", "base": "en.lproj/Localizable.strings",
         "translations": {l: f"{l}.lproj/Localizable.strings" for l in ["de", "fr", "ja"]}},
        {"name": "i18n", "format": "json", "plurals": "i18next", "base": "i18n/en.json",
         "translations": {l: f"i18n/{l}.json" for l in ["de", "fr", "ja"]}},
    ],
}


def xcstrings(de_done, fr_eps, ja_eps, extra=None):
    strings = {
        "Done": {"localizations": {"de": unit(de_done[0], de_done[1]), "fr": unit("OK"), "ja": unit("完了")}},
        "Hi %@": {"localizations": {"de": unit("Hallo %1$@"), "fr": unit("Salut %@"), "ja": unit("%@さん")}},
        "%lld episodes": {"localizations": {
            "en": plural(one="One episode", other="%lld episodes"),
            "de": plural(one="Eine Folge", other="%lld Folgen"),
            "fr": fr_eps, "ja": ja_eps}},
        "debug-only": {"shouldTranslate": False},
    }
    strings.update(extra or {})
    return {"sourceLanguage": "en", "version": "1.0", "strings": strings}


GOOD = {
    "l10n.json": CONFIG,
    "Localizable.xcstrings": xcstrings(("Fertig", "translated"),
                                       plural(one="%lld épisode", many="%lld d'épisodes", other="%lld épisodes"),
                                       unit("%lld 話")),  # plain string against a source plural
    "res/values/strings.xml": android('<string name="app_name" translatable="false">App</string>'
                                      '<string name="hello">Hello %s</string><string name="pct">%.1f %%</string>'
                                      '<string-array name="tabs"><item>Home</item><item>Search</item></string-array>'
                                      '<plurals name="eps"><item quantity="one">One episode</item>'
                                      '<item quantity="other">%d episodes</item></plurals>'),
    "res/values-de/strings.xml": android('<string name="hello">Hallo %1$s</string><string name="pct">%.1f %%</string>'
                                         '<string-array name="tabs"><item>Start</item><item>Suche</item></string-array>'
                                         '<plurals name="eps"><item quantity="one">Eine Folge</item>'
                                         '<item quantity="other">%d Folgen</item></plurals>'),
    "res/values-fr/strings.xml": android('<string name="hello">Salut %s</string><string name="pct">%.1f %%</string>'
                                         '<string-array name="tabs"><item>Accueil</item><item>Recherche</item></string-array>'
                                         '<plurals name="eps"><item quantity="one">%d épisode</item>'
                                         '<item quantity="many">%d d\'épisodes</item>'
                                         '<item quantity="other">%d épisodes</item></plurals>'),
    "res/values-ja/strings.xml": android('<string name="hello">%sさん</string><string name="pct">%.1f %%</string>'
                                         '<string-array name="tabs"><item>ホーム</item><item>検索</item></string-array>'
                                         '<plurals name="eps"><item quantity="other">%d 話</item></plurals>'),
    "res/xml/locales_config.xml": locales("en", "de", "fr", "ja"),
    "locales/en.json": {"home": {"title": "Home", "greeting": "Hi {name}"},
                        "games": "{count, plural, one {# game} other {# games}}",
                        "who": "{gender, select, female {She} male {He} other {They}} won",
                        "left": "{n, plural, =0 {None left} one {One left} other {{n} left}}"},
    "locales/de.json": {"home": {"title": "Start", "greeting": "Hallo {name}"},
                        "games": "{count, plural, one {# Spiel} other {# Spiele}}",
                        "who": "{gender, select, female {Sie} male {Er} other {Sie}} hat gewonnen",
                        "left": "{n, plural, =0 {Keiner übrig} =1 {Einer übrig} other {{n} übrig}}"},
    "locales/fr.json": {"home": {"title": "Accueil", "greeting": "Salut {name}"},
                        "games": "{count, plural, one {# partie} many {# de parties} other {# parties}}",
                        "who": "{gender, select, female {Elle} male {Il} other {Iel}} a gagné",
                        "left": "{n, plural, one {# restant} many {# de restants} other {# restants}}"},
    "locales/ja.json": {"home": {"title": "ホーム", "greeting": "{name}さん"},
                        "games": "{count, plural, other {# ゲーム}}",
                        "who": "{gender, select, other {勝者}}",
                        "left": "{n, plural, other {残り#}}"},
    "en.lproj/Localizable.strings": '/* Help link */\n"help" = "See https://x.dev/help";\n"sale" = "50% off";\n'
                                    '"multi" = "Line one\nline two";\n// trailing comment\n',
    "de.lproj/Localizable.strings": '"help" = "Siehe https://x.dev/help";\n"sale" = "50 % Rabatt";\n"multi" = "Zeile eins\nZeile zwei";\n',
    "fr.lproj/Localizable.strings": '"help" = "Voir https://x.dev/help";\n"sale" = "50 % de réduction";\n"multi" = "Ligne un\nligne deux";\n',
    "ja.lproj/Localizable.strings": '"help" = "https://x.dev/help を参照";\n"sale" = "50%オフ";\n"multi" = "一行目\n二行目";\n',
    "i18n/en.json": {"step_one": "Step one", "eps_one": "{{count}} episode", "eps_other": "{{count}} episodes"},
}
GOOD["i18n/de.json"] = {"step_one": "Schritt eins", "eps_one": "{{count}} Folge", "eps_other": "{{count}} Folgen"}
GOOD["i18n/fr.json"] = {"step_one": "Étape un", "eps_one": "{{count}} épisode", "eps_many": "{{count}} d'épisodes",
                        "eps_other": "{{count}} épisodes"}
GOOD["i18n/ja.json"] = {"step_one": "ステップ1", "eps_other": "{{count}} 話"}
GOOD["i18n/en.json"] = {"step": "Step one", "eps_one": "{{count}} episode", "eps_other": "{{count}} episodes"}
for l, s in (("de", "Schritt eins"), ("fr", "Étape un"), ("ja", "ステップ1")):
    GOOD[f"i18n/{l}.json"]["step"] = GOOD[f"i18n/{l}.json"].pop("step_one")

BAD = dict(GOOD)
BAD.update({
    "Localizable.xcstrings": xcstrings(("Fertig", "needs_review"),                     # needs review
                                       plural(one="Un épisode", other="épisodes"),     # no many; other drops number
                                       unit("%lld 話"),
                                       {"New": {}}),                                   # no translation
    "res/values-de/strings.xml": android('<string name="hello">Hallo</string><string name="pct">%.1f %%</string>'
                                         '<string-array name="tabs"><item>Start</item></string-array>'
                                         '<plurals name="eps"><item quantity="one">Eine Folge</item></plurals>'),
    "res/values-fr/strings.xml": android('<string name="hello">Salut %d</string><string name="pct">Pourcentage</string>'
                                         '<string-array name="tabs"><item>Accueil</item><item>Recherche</item></string-array>'
                                         '<plurals name="eps"><item quantity="one">Un épisode</item>'
                                         '<item quantity="many">%d d\'épisodes</item>'
                                         '<item quantity="other">%d épisodes</item></plurals>'),
    "res/xml/locales_config.xml": locales("en", "fr", "ja", "it"),
    "locales/de.json": {"home": {"greeting": "Hallo {nam}"}, "games": "", "extra": "x",
                        "who": "{gender, select, female {Sie} male {Er}} hat gewonnen",
                        "left": "{n, plural, one {Einer übrig} other {Viele übrig}"},
    "locales/fr.json": {"home": {"title": "Accueil", "greeting": "Salut {name}"},
                        "games": "{count, plural, one {# partie} other {# parties}}",
                        "who": "{gender, select, female {Elle} male {Il} other {Iel}} a gagné"},
    "i18n/de.json": {"step": "Schritt eins", "eps_one": "{{count}} Folge"},
    "i18n/fr.json": {"step": "Étape un", "eps": "{{count}} épisodes"},
    "de.lproj/Localizable.strings": '"help" = "Siehe https://x.dev/help";\n"sale" = "50 % Rabatt";\n',
})

EXPECTED = [
    "[xc de] 'Done' needs review",
    "[xc de] 'New' has no translation",
    "[xc fr] '%lld episodes' lacks plural forms ['many'] that fr needs",
    "[xc fr] '%lld episodes'[other] has specifiers []",
    "[android de] 'hello' has specifiers [], the source has [%1$s]",
    "[android de] 'tabs[1]' has no translation",
    "[android de] 'eps' lacks plural forms ['other'] that de needs",
    "[android fr] 'hello' has specifiers [%1$d], the source has [%1$s]",
    "[android fr] 'pct' has specifiers [], the source has [%1$f]",
    "[web de] 'home.title' has no translation",
    "[web de] 'extra' is not in the source",
    "[web de] 'games' is empty",
    "[web de] 'home.greeting' has placeholders ['nam'], the source has ['name']",
    "[web de] 'who' ICU select 'gender' has no 'other' branch",
    "[web fr] 'games' ICU plural 'count' lacks ['many'] that fr needs",
    "[i18n de] 'eps' lacks plural forms ['other'] that de needs",
    "does not declare 'de'",
    "declares 'it'",
    "[strings de] 'multi' has no translation",
    "[web de] 'left' ICU plural 'n' drops the number in ['other']",
    "[web de] 'left' plural 'n' is never closed",
    "[i18n fr] 'eps' lacks plural forms ['many', 'one'] that fr needs",
]

if __name__ == "__main__":
    for name, files in (("good", GOOD), ("bad", BAD)):
        shutil.rmtree(HERE / name, ignore_errors=True)
        write(HERE / name, files)
    (HERE / "expected-bad.txt").write_text("\n".join(EXPECTED) + "\n", encoding="utf-8")
